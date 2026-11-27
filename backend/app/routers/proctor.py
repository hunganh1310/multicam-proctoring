"""API cho giám thị: quản lý ca thi, câu hỏi, thí sinh; xem lượt thi và duyệt sự kiện."""
from __future__ import annotations

import csv
import io
import json
import time

import cv2
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..auth import hash_password, require_proctor
from ..config import get_settings
from ..db import get_db
from ..models import Attempt, Event, EventStatus, Exam, ExamCandidate, Question, Role, User
from ..schemas import (
    AttemptDetail,
    AttemptOut,
    CandidateIn,
    EventOut,
    EventReview,
    ExamDetail,
    ExamIn,
    ExamOut,
    QuestionIn,
    QuestionOut,
    UserOut,
)
from ..streaming.service import service
from .auth import user_out
from .common import attempt_out, event_out, read_image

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
        n_questions=len(e.questions), n_candidates=len(e.candidates), **kw,
    )


# ---------------------------------------------------------------- ca thi
@router.get("/exams", response_model=list[ExamOut])
def list_exams(db: Session = Depends(get_db)):
    return [_exam_out(e) for e in db.query(Exam).order_by(Exam.id.desc()).all()]


@router.post("/exams", response_model=ExamOut)
def create_exam(body: ExamIn, db: Session = Depends(get_db), user: User = Depends(require_proctor)):
    e = Exam(**body.model_dump(), created_by=user.id)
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
    for k, v in body.model_dump().items():
        setattr(e, k, v)
    db.commit()
    return _exam_out(e)


@router.delete("/exams/{exam_id}")
def delete_exam(exam_id: int, db: Session = Depends(get_db)):
    db.delete(_exam_or_404(db, exam_id))
    db.commit()
    return {"ok": True}


@router.put("/exams/{exam_id}/questions", response_model=list[QuestionOut])
def replace_questions(exam_id: int, body: list[QuestionIn], db: Session = Depends(get_db)):
    e = _exam_or_404(db, exam_id)
    for q in body:
        if not 0 <= q.correct_index < len(q.options):
            raise HTTPException(400, f"Đáp án đúng không hợp lệ ở câu: {q.text[:40]}")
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
async def import_questions(exam_id: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    try:
        qs = parse_questions(file.filename or "", await file.read())
    except Exception as e:
        raise HTTPException(400, f"File không hợp lệ: {e}") from e
    e = _exam_or_404(db, exam_id)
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
@router.get("/candidates", response_model=list[UserOut])
def list_candidates(db: Session = Depends(get_db)):
    return [user_out(u) for u in db.query(User).filter(User.role == Role.candidate).order_by(User.username)]


@router.post("/candidates", response_model=UserOut)
def create_candidate(body: CandidateIn, db: Session = Depends(get_db)):
    if db.query(User).filter(User.username == body.username).first():
        raise HTTPException(409, "Tên đăng nhập đã tồn tại")
    u = User(username=body.username, password_hash=hash_password(body.password), full_name=body.full_name, role=Role.candidate)
    db.add(u)
    db.commit()
    return user_out(u)


@router.post("/candidates/{user_id}/photo", response_model=UserOut)
async def upload_photo(user_id: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Ảnh chân dung tham chiếu (ảnh thẻ) dùng để xác thực danh tính."""
    u = db.get(User, user_id)
    if not u or u.role != Role.candidate:
        raise HTTPException(404, "Không tìm thấy thí sinh")
    if not service.analyzer_ready.wait(timeout=60) or service.analyzer is None:
        raise HTTPException(503, f"Mô hình CV chưa sẵn sàng: {service.analyzer_error}")
    img = await read_image(file)
    emb, msg = service.analyzer.face.enroll(img)
    if emb is None:
        raise HTTPException(400, msg)
    s = get_settings()
    path = s.faces_dir / f"user_{u.id}.jpg"
    cv2.imwrite(str(path), img)
    u.face_embedding = emb.tobytes()
    u.face_image = path.name
    db.commit()
    return user_out(u)


# ---------------------------------------------------------------- giám sát
@router.get("/exams/{exam_id}/attempts", response_model=list[AttemptOut])
def exam_attempts(exam_id: int, db: Session = Depends(get_db)):
    atts = db.query(Attempt).filter(Attempt.exam_id == exam_id).order_by(Attempt.risk_score.desc()).all()
    return [attempt_out(a) for a in atts]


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
            "confirmed_events": sum(1 for ev in a.events if ev.status == EventStatus.confirmed),
            "open_events": sum(1 for ev in a.events if ev.status == EventStatus.open),
        })
    return {"exam": e.title, "generated_at": time.time(), "rows": rows}
