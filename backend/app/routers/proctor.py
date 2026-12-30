"""API cho giám thị: quản lý ca thi, câu hỏi, thí sinh; xem lượt thi và duyệt sự kiện."""
from __future__ import annotations

import csv
import io
import json
import logging
import shutil
import time
from collections.abc import Callable

import cv2
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from .. import seb

from ..auth import hash_password, require_proctor
from ..config import get_settings
from ..db import get_db
from ..models import Attempt, AttemptStatus, Event, EventStatus, Exam, ExamCandidate, Question, Role, User
from ..schemas import (
    AttemptDetail,
    AttemptOut,
    CandidateIn,
    CandidateOut,
    CandidateUpdate,
    EventOut,
    EventReview,
    ExamDetail,
    ExamIn,
    ExamOut,
    QuestionIn,
    QuestionOut,
    TerminateIn,
)
from ..streaming.service import service
from ..utils import as_utc
from .auth import user_out
from .common import attempt_out, event_out, face_analyzer, finish_attempt, read_image
from .ws import WS_SUBMITTED

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["proctor"], dependencies=[Depends(require_proctor)])


def _exam_or_404(db: Session, exam_id: int) -> Exam:
    e = db.get(Exam, exam_id)
    if not e:
        raise HTTPException(404, "Không tìm thấy ca thi")
    return e


def _exam_out(e: Exam, cls=ExamOut, **kw):
    return cls(
        id=e.id, title=e.title, description=e.description, duration_min=e.duration_min,
        require_side_camera=e.require_side_camera, record_raw=e.record_raw,
        shuffle_questions=e.shuffle_questions, created_at=e.created_at,
        n_questions=len(e.questions), n_candidates=len(e.candidates),
        seb_config_key=e.seb_config_key, seb_quit_password_set=bool(e.seb_quit_password), **kw,
    )


_SEB_FIELDS = ("seb_config_key", "seb_quit_password")


def _apply_exam(e: Exam, body: ExamIn) -> None:
    """Gán trường từ body; trường SEB chỉ đổi khi có mặt trong body (không xoá khi frontend cũ không gửi)."""
    for k, v in body.model_dump(exclude=set(_SEB_FIELDS)).items():
        setattr(e, k, v)
    given = body.model_fields_set
    if "seb_quit_password" in given:
        new_pw = body.seb_quit_password or None
        if new_pw != e.seb_quit_password:
            e.seb_quit_password = new_pw
            if "seb_config_key" not in given:
                e.seb_config_key = None  # cấu hình .seb đổi -> Config Key tự tính lại
    if "seb_config_key" in given:
        e.seb_config_key = body.seb_config_key


# ---------------------------------------------------------------- ca thi
@router.get("/exams", response_model=list[ExamOut])
def list_exams(db: Session = Depends(get_db)):
    return [_exam_out(e) for e in db.query(Exam).order_by(Exam.id.desc()).all()]


@router.post("/exams", response_model=ExamOut)
def create_exam(body: ExamIn, db: Session = Depends(get_db), user: User = Depends(require_proctor)):
    e = Exam(created_by=user.id)
    _apply_exam(e, body)
    db.add(e)
    db.commit()
    db.refresh(e)
    return _exam_out(e)


@router.get("/exams/{exam_id}", response_model=ExamDetail)
def get_exam(exam_id: int, db: Session = Depends(get_db)):
    e = _exam_or_404(db, exam_id)
    return _exam_out(
        e, ExamDetail,
        questions=[QuestionOut.model_validate(q) for q in e.questions],
        candidate_ids=[c.user_id for c in e.candidates],
    )


@router.put("/exams/{exam_id}", response_model=ExamOut)
def update_exam(exam_id: int, body: ExamIn, db: Session = Depends(get_db)):
    e = _exam_or_404(db, exam_id)
    _apply_exam(e, body)
    db.commit()
    return _exam_out(e)


@router.get("/exams/{exam_id}/seb")
def exam_seb_file(exam_id: int, db: Session = Depends(get_db)):
    """File cấu hình Safe Exam Browser (.seb, XML plist không mã hoá) cho ca thi.

    Config Key tính từ đúng nội dung file này được lưu vào ca thi (ghi đè giá trị cũ) và trả
    trong header `X-SEB-Config-Key`.
    """
    e = _exam_or_404(db, exam_id)
    cfg = seb.exam_seb_config(e)
    e.seb_config_key = seb.config_key(cfg)
    db.commit()
    return Response(
        seb.seb_file_bytes(cfg),
        media_type="application/seb",
        headers={"Content-Disposition": f'attachment; filename="exam_{e.id}.seb"',
                 "X-SEB-Config-Key": e.seb_config_key},
    )


@router.delete("/exams/{exam_id}")
def delete_exam(exam_id: int, db: Session = Depends(get_db)):
    """Xoá ca thi cùng mọi lượt thi, sự kiện và file bằng chứng.

    SQLite cấp lại id lượt thi đã xoá cho lượt thi mới, nên bộ xử lý và file của lượt cũ phải được dọn hết: nếu không,
    thí sinh mới sẽ bị so với khuôn mặt của người cũ."""
    e = _exam_or_404(db, exam_id)
    with service.finish_lock:  # không thí sinh nào bắt đầu làm bài trong lúc đang xoá
        attempts = db.query(Attempt.id, Attempt.status).filter(Attempt.exam_id == exam_id).all()
        if any(st == AttemptStatus.in_progress for _, st in attempts):
            raise HTTPException(409, "Đang có thí sinh làm bài trong ca thi này, không thể xoá. Hãy kết thúc bài thi của họ trước.")
        attempt_ids = [aid for aid, _ in attempts]
        for aid in attempt_ids:
            service.end_attempt(aid)
        db.delete(e)
        db.commit()
        for aid in attempt_ids:
            service.end_attempt(aid)  # camera kịp nối lại trong lúc xoá sẽ tạo bộ xử lý mới
            if aid in service.main_conns or aid in service.side_conns:
                service.close_cameras(aid, {"type": "terminated", "reason": "Ca thi đã bị xoá."}, WS_SUBMITTED)
    _delete_attempt_files(attempt_ids)
    return {"ok": True}


def _check_questions_editable(db: Session, exam_id: int) -> None:
    """Đổi câu hỏi khi đã có người làm bài sẽ xoá đáp án đã lưu (khoá ngoại CASCADE) và làm sai điểm. Gọi khi giữ `finish_lock`."""
    if db.query(Attempt.id).filter(Attempt.exam_id == exam_id,
                                   Attempt.status.in_((AttemptStatus.in_progress, AttemptStatus.submitted))).first():
        raise HTTPException(409, "Ca thi đã có thí sinh làm bài nên không đổi được câu hỏi. Hãy tạo ca thi mới nếu cần đề khác.")


@router.put("/exams/{exam_id}/questions", response_model=list[QuestionOut])
def replace_questions(exam_id: int, body: list[QuestionIn], db: Session = Depends(get_db)):
    e = _exam_or_404(db, exam_id)
    for q in body:
        if not 0 <= q.correct_index < len(q.options):
            raise HTTPException(400, f"Đáp án đúng không hợp lệ ở câu: {q.text[:40]}")
    with service.finish_lock:  # không thí sinh nào bắt đầu làm bài trong lúc đang thay câu hỏi
        if [(q.text, q.options, q.correct_index) for q in e.questions] != [(q.text, q.options, q.correct_index) for q in body]:
            _check_questions_editable(db, exam_id)
            e.questions.clear()
            db.flush()
            for i, q in enumerate(body):
                e.questions.append(Question(order=i, text=q.text, options=q.options, correct_index=q.correct_index))
            db.commit()
    return [QuestionOut.model_validate(q) for q in e.questions]


def parse_questions(filename: str, raw: bytes) -> list[QuestionIn]:
    """JSON: [{text, options, correct_index}] ; CSV: text,A,B,C,D,answer (answer là A-D hoặc 0-3)."""
    text = raw.decode("utf-8-sig")
    if filename.lower().endswith(".json"):
        return [QuestionIn(**q) for q in json.loads(text)]
    rows = list(csv.reader(io.StringIO(text)))
    if rows and rows[0] and rows[0][0].strip().lower() in ("text", "question", "câu hỏi"):
        rows = rows[1:]
    out = []
    for r in rows:
        r = [c.strip() for c in r if c is not None]
        if len(r) < 4:
            continue
        ans = r[-1].upper()
        opts = [o for o in r[1:-1] if o]
        idx = "ABCDEFGH".index(ans) if ans in "ABCDEFGH" and len(ans) == 1 else int(ans)
        out.append(QuestionIn(text=r[0], options=opts, correct_index=idx))
    return out


@router.post("/exams/{exam_id}/questions/import", response_model=list[QuestionOut])
def import_questions(exam_id: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    try:
        qs = parse_questions(file.filename or "", file.file.read())
    except Exception as e:
        raise HTTPException(400, f"File không hợp lệ: {e}") from e
    e = _exam_or_404(db, exam_id)
    with service.finish_lock:
        _check_questions_editable(db, exam_id)
        base = len(e.questions)
        for i, q in enumerate(qs):
            e.questions.append(Question(order=base + i, text=q.text, options=q.options, correct_index=q.correct_index))
        db.commit()
    return [QuestionOut.model_validate(q) for q in e.questions]


@router.put("/exams/{exam_id}/candidates")
def set_candidates(exam_id: int, user_ids: list[int], db: Session = Depends(get_db)):
    e = _exam_or_404(db, exam_id)
    keep = set(user_ids)
    e.candidates[:] = [c for c in e.candidates if c.user_id in keep]
    have = {c.user_id for c in e.candidates}
    for uid in keep - have:
        u = db.get(User, uid)
        if u and u.role == Role.candidate:
            e.candidates.append(ExamCandidate(user_id=uid))
    db.commit()
    return {"candidate_ids": [c.user_id for c in e.candidates]}


# ---------------------------------------------------------------- thí sinh
def _candidate_or_404(db: Session, user_id: int) -> User:
    """Chỉ trả tài khoản thí sinh: API này không được đụng tới tài khoản giám thị."""
    u = db.get(User, user_id)
    if not u or u.role != Role.candidate:
        raise HTTPException(404, "Không tìm thấy thí sinh")
    return u


def _candidates_out(db: Session, users: list[User]) -> list[CandidateOut]:
    """Kèm số ca thi / lượt thi, đếm bằng 2 truy vấn gộp cho cả danh sách."""
    q_exams = db.query(ExamCandidate.user_id, func.count()).group_by(ExamCandidate.user_id)
    q_attempts = db.query(
        Attempt.user_id, func.count(), func.sum(case((Attempt.status == AttemptStatus.in_progress, 1), else_=0)),
    ).group_by(Attempt.user_id)
    if len(users) == 1:
        q_exams = q_exams.filter(ExamCandidate.user_id == users[0].id)
        q_attempts = q_attempts.filter(Attempt.user_id == users[0].id)
    n_exams = {uid: n for uid, n in q_exams}
    attempts = {uid: (n, doing) for uid, n, doing in q_attempts}
    out = []
    for u in users:
        n_attempts, doing = attempts.get(u.id, (0, 0))
        out.append(CandidateOut(**user_out(u).model_dump(), created_at=as_utc(u.created_at),
                                n_exams=n_exams.get(u.id, 0), n_attempts=n_attempts, in_progress=doing > 0))
    return out


def _candidate_out(db: Session, u: User) -> CandidateOut:
    return _candidates_out(db, [u])[0]


def _delete_personal_files(user_id: int, attempt_ids: list[int]) -> None:
    """Xoá ảnh khuôn mặt, bằng chứng và khung thô của thí sinh. Lỗi file chỉ ghi log (CSDL đã xoá xong)."""
    s = get_settings()
    for name in (f"user_{user_id}.jpg", f"user_{user_id}_self.jpg"):
        try:
            (s.faces_dir / name).unlink(missing_ok=True)
        except OSError as e:
            log.warning("Không xoá được ảnh khuôn mặt %s: %s", name, e)
    _delete_attempt_files(attempt_ids)


def _delete_attempt_files(attempt_ids: list[int]) -> None:
    """Xoá bằng chứng và khung thô của các lượt thi."""
    s = get_settings()
    for aid in attempt_ids:
        # Khung thô: attempt_{id}_{thời gian}, mỗi lần chạy bộ xử lý một thư mục (xem RawRecorder)
        for d in (s.evidence_dir / f"attempt_{aid}", *s.recordings_dir.glob(f"attempt_{aid}_*")):
            if d.exists():
                shutil.rmtree(d, onerror=lambda _f, p, exc: log.warning("Không xoá được %s: %s", p, exc[1]))


@router.get("/candidates", response_model=list[CandidateOut])
def list_candidates(db: Session = Depends(get_db)):
    return _candidates_out(db, db.query(User).filter(User.role == Role.candidate).order_by(User.username).all())


@router.post("/candidates", response_model=CandidateOut)
def create_candidate(body: CandidateIn, db: Session = Depends(get_db)):
    if db.query(User).filter(User.username == body.username).first():
        raise HTTPException(409, "Tên đăng nhập đã tồn tại")
    u = User(username=body.username, password_hash=hash_password(body.password), full_name=body.full_name, role=Role.candidate)
    db.add(u)
    db.commit()
    return _candidate_out(db, u)


@router.put("/candidates/{user_id}", response_model=CandidateOut)
def update_candidate(user_id: int, body: CandidateUpdate, db: Session = Depends(get_db)):
    u = _candidate_or_404(db, user_id)
    u.full_name = body.full_name
    if body.password is not None:
        u.password_hash = hash_password(body.password)
    db.commit()
    return _candidate_out(db, u)


@router.delete("/candidates/{user_id}")
def delete_candidate(user_id: int, db: Session = Depends(get_db), user: User = Depends(require_proctor)):
    """Xoá tài khoản thí sinh cùng toàn bộ lượt thi, sự kiện và file dữ liệu cá nhân."""
    u = _candidate_or_404(db, user_id)
    attempts = db.query(Attempt).filter(Attempt.user_id == user_id).all()
    if any(a.status == AttemptStatus.in_progress for a in attempts):
        raise HTTPException(409, "Thí sinh đang làm bài thi, không thể xoá. Hãy dừng bài thi của thí sinh này trước rồi thử lại.")
    attempt_ids = [a.id for a in attempts]
    for aid in attempt_ids:
        service.end_attempt(aid)  # lượt đang kiểm tra thiết bị: dừng luồng nền trước khi xoá bản ghi
    for a in attempts:
        db.delete(a)  # kéo theo Answer, Event
    db.query(ExamCandidate).filter(ExamCandidate.user_id == user_id).delete(synchronize_session=False)
    db.flush()
    db.delete(u)
    db.commit()
    for aid in attempt_ids:
        service.end_attempt(aid)  # camera kịp nối lại trong lúc xoá sẽ tạo bộ xử lý mới
    _delete_personal_files(user_id, attempt_ids)
    log.info("Giám thị %s xoá thí sinh id=%s (%d lượt thi)", user.username, user_id, len(attempt_ids))
    return {"ok": True}


@router.post("/candidates/{user_id}/photo", response_model=CandidateOut)
def upload_photo(user_id: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Ảnh chân dung tham chiếu (ảnh thẻ) dùng để xác thực danh tính."""
    u = _candidate_or_404(db, user_id)
    fa = face_analyzer()
    img = read_image(file)
    emb, msg = fa.enroll(img)
    if emb is None:
        raise HTTPException(400, msg)
    s = get_settings()
    path = s.faces_dir / f"user_{u.id}.jpg"
    cv2.imwrite(str(path), img)
    u.face_embedding = emb.tobytes()
    u.face_image = path.name
    db.commit()
    return _candidate_out(db, u)


# ---------------------------------------------------------------- giám sát
@router.get("/exams/{exam_id}/attempts", response_model=list[AttemptOut])
def exam_attempts(exam_id: int, db: Session = Depends(get_db)):
    atts = db.query(Attempt).filter(Attempt.exam_id == exam_id).order_by(Attempt.risk_score.desc()).all()
    return [attempt_out(a) for a in atts]


@router.get("/exams/{exam_id}/events", response_model=list[EventOut])
def exam_events(exam_id: int, limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    """Các cảnh báo gần nhất của cả ca thi, mới nhất trước (bỏ các cảnh báo đã bác bỏ)."""
    _exam_or_404(db, exam_id)
    evs = (db.query(Event).join(Attempt).filter(Attempt.exam_id == exam_id, Event.status != EventStatus.dismissed)
           .order_by(Event.alert_ts.desc(), Event.id.desc()).limit(limit))
    return [event_out(e) for e in evs]


@router.get("/attempts/{attempt_id}", response_model=AttemptDetail)
def attempt_detail(attempt_id: int, db: Session = Depends(get_db)):
    a = db.get(Attempt, attempt_id)
    if not a:
        raise HTTPException(404, "Không tìm thấy lượt thi")
    return attempt_out(a, AttemptDetail, events=[event_out(e) for e in a.events], exam_title=a.exam.title)


@router.get("/attempts/{attempt_id}/live")
def attempt_live(attempt_id: int):
    p = service.find_processor(attempt_id)
    if not p:
        return {"attempt_id": attempt_id, "online": False}
    return {"online": True, **p.status(), "timings": p.analyzer.timings.summary() if p.analyzer else {}}


def _change_pause(db: Session, attempt_id: int, change: Callable[[int], bool], error: str) -> dict:
    a = db.get(Attempt, attempt_id)
    if not a:
        raise HTTPException(404, "Không tìm thấy lượt thi")
    with service.finish_lock:  # không chen vào giữa lúc nộp bài / dừng hẳn
        db.refresh(a)
        if a.status != AttemptStatus.in_progress:
            raise HTTPException(409, "NOT_IN_PROGRESS")
        if not change(attempt_id):  # lưu CSDL + báo thí sinh/giám thị qua WS
            raise HTTPException(409, error)
        db.refresh(a)
    return {"ok": True, "paused": a.paused_at is not None, "pause_reason": a.pause_reason,
            "pause_count": a.pause_count or 0, "paused_total_s": round(a.paused_total_s or 0.0, 1)}


@router.post("/attempts/{attempt_id}/pause")
def pause_attempt(attempt_id: int, db: Session = Depends(get_db), user: User = Depends(require_proctor)):
    """Giám thị tạm dừng bài thi: đồng hồ đứng yên tới khi giám thị cho tiếp tục."""
    out = _change_pause(db, attempt_id, service.proctor_pause, "ALREADY_PAUSED")
    log.info("Giám thị %s tạm dừng lượt thi %s", user.username, attempt_id)
    return out


@router.post("/attempts/{attempt_id}/resume")
def resume_attempt(attempt_id: int, db: Session = Depends(get_db), user: User = Depends(require_proctor)):
    """Giám thị cho bài thi đang tạm dừng (vì bất kỳ lý do nào) tiếp tục."""
    out = _change_pause(db, attempt_id, service.proctor_resume, "NOT_PAUSED")
    log.info("Giám thị %s cho lượt thi %s tiếp tục", user.username, attempt_id)
    return out


@router.post("/attempts/{attempt_id}/terminate", response_model=AttemptOut)
def terminate_attempt(attempt_id: int, body: TerminateIn | None = None, db: Session = Depends(get_db),
                      user: User = Depends(require_proctor)):
    """Giám thị dừng hẳn (đình chỉ) bài thi: chấm điểm từ đáp án đã lưu, thí sinh không làm tiếp được."""
    a = db.get(Attempt, attempt_id)
    if not a:
        raise HTTPException(404, "Không tìm thấy lượt thi")
    reason = (body.reason if body else None) or None
    if a.status == AttemptStatus.submitted or finish_attempt(
            db, a, terminated_by=user.id, terminate_reason=reason) is None:
        raise HTTPException(409, "ALREADY_ENDED")
    service.close_cameras(a.id, {"type": "terminated", "reason": a.terminate_reason}, WS_SUBMITTED)
    log.info("Giám thị %s đình chỉ lượt thi %s", user.username, attempt_id)
    return attempt_out(a)


@router.patch("/events/{event_id}", response_model=EventOut)
def review_event(event_id: int, body: EventReview, db: Session = Depends(get_db), user: User = Depends(require_proctor)):
    e = db.get(Event, event_id)
    if not e:
        raise HTTPException(404, "Không tìm thấy sự kiện")
    e.status = EventStatus(body.status)
    e.review_note = body.note
    e.reviewed_by = user.id
    db.flush()
    risk = service.recompute_risk(db, e.attempt_id)
    db.commit()
    att = db.get(Attempt, e.attempt_id)
    service.emit(e.attempt_id, att.exam_id if att else 0,
                 {"type": "review", "attempt_id": e.attempt_id, "event_id": e.id, "status": body.status, "risk": risk})
    return event_out(e)


@router.get("/exams/{exam_id}/results")
def exam_results(exam_id: int, db: Session = Depends(get_db)):
    e = _exam_or_404(db, exam_id)
    rows = []
    for a in db.query(Attempt).filter(Attempt.exam_id == exam_id):
        rows.append({
            "username": a.user.username, "full_name": a.user.full_name, "status": a.status.value,
            "score": a.score, "risk_score": a.risk_score,
            "terminated": a.terminated, "terminate_reason": a.terminate_reason,
            "confirmed_events": sum(1 for ev in a.events if ev.status == EventStatus.confirmed),
            "open_events": sum(1 for ev in a.events if ev.status == EventStatus.open),
        })
    return {"exam": e.title, "generated_at": time.time(), "rows": rows}
