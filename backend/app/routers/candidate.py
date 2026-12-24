"""API cho thí sinh: vào phòng thi, xác thực khuôn mặt, làm bài, nộp bài."""
from __future__ import annotations

import random
import secrets
import time
from datetime import datetime, timezone

import cv2
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from sqlalchemy.orm import Session

from .. import seb
from ..auth import require_candidate
from ..config import get_settings
from ..db import get_db
from ..models import Answer, Attempt, AttemptStatus, Exam, ExamCandidate, User
from ..audio.monitor import DEFAULT_SPEECH_DB, AudioProfile, clamp_profile
from ..schemas import AnswerIn, AudioProfileIn, BrowserEventIn, DeskLineIn, QuestionPublic
from ..streaming.service import service
from ..utils import as_utc, public_base_url, remaining_seconds
from .common import read_image

router = APIRouter(prefix="/api", tags=["candidate"])


def _own_attempt(db: Session, attempt_id: int, user: User, request: Request | None = None) -> Attempt:
    """Lượt thi của chính thí sinh; nếu có `request` thì kiểm tra thêm header SEB (khi SEB_ENFORCE)."""
    a = db.get(Attempt, attempt_id)
    if not a or a.user_id != user.id:
        raise HTTPException(404, "Không tìm thấy lượt thi")
    if request is not None:
        seb.require_seb(request, db, a.exam)
    return a


def _remaining(a: Attempt) -> float:
    """Thời gian còn lại, đã bù tổng thời gian tạm dừng (đang dừng thì đồng hồ đứng yên)."""
    return remaining_seconds(a.exam.duration_min * 60.0, a.started_at, datetime.now(timezone.utc),
                             a.paused_total_s or 0.0, a.paused_at)


def _check_not_paused(a: Attempt) -> None:
    if a.paused_at is not None and a.status == AttemptStatus.in_progress:
        raise HTTPException(409, "PAUSED")


def _attempt_info(a: Attempt) -> dict:
    p = service.find_processor(a.id)
    prof = AudioProfile.from_json(a.audio_profile)
    return {
        "attempt_id": a.id,
        "exam_id": a.exam_id,
        "exam_title": a.exam.title,
        "duration_min": a.exam.duration_min,
        "require_side_camera": a.exam.require_side_camera,
        "status": a.status.value,
        "verified": a.verified,
        "verify_score": a.verify_score,
        "desk_line": a.desk_line,
        "phone_url": f"{public_base_url()}/phone/{a.id}?t={a.phone_token}",
        "consent_at": a.consent_at,
        "capture_hz": get_settings().effective_capture_hz,
        "seb_enforce": get_settings().seb_enforce,
        "cameras": p.connected if p else {"main": False, "side": False},
        "side_source": p.side_source if p else None,
        "remaining_s": _remaining(a),
        "paused": a.paused_at is not None,
        "pause_reason": (p.monitor.pause_reason if p and p.monitor.paused else ("LOUD_NOISE" if a.paused_at else None)),
        "pause_count": a.pause_count or 0,
        "pause_manual": bool(p.monitor.manual) if p and p.monitor.paused else (a.paused_at is not None and (a.pause_count or 0) >= 4),
        "audio_profile": {**prof.to_dict(), "calibrated": bool(a.audio_profile)},
    }


@router.get("/me/exams")
def my_exams(db: Session = Depends(get_db), user: User = Depends(require_candidate)):
    out = []
    for ec in db.query(ExamCandidate).filter(ExamCandidate.user_id == user.id):
        a = db.query(Attempt).filter(Attempt.exam_id == ec.exam_id, Attempt.user_id == user.id).first()
        e = ec.exam
        out.append({
            "exam_id": e.id, "title": e.title, "description": e.description, "duration_min": e.duration_min,
            "n_questions": len(e.questions), "attempt_id": a.id if a else None,
            "status": a.status.value if a else "not_started", "score": a.score if a and a.status == AttemptStatus.submitted else None,
        })
    return out


@router.post("/me/exams/{exam_id}/attempt")
def open_attempt(exam_id: int, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_candidate)):
    if not db.query(ExamCandidate).filter_by(exam_id=exam_id, user_id=user.id).first():
        raise HTTPException(403, "Bạn không có tên trong ca thi này")
    exam = db.get(Exam, exam_id)
    seb.require_seb(request, db, exam)
    a = db.query(Attempt).filter_by(exam_id=exam_id, user_id=user.id).first()
    if a is None:
        order = [q.id for q in exam.questions]
        if exam.shuffle_questions:
            random.shuffle(order)
        a = Attempt(exam_id=exam_id, user_id=user.id, phone_token=secrets.token_urlsafe(24),
                    status=AttemptStatus.checking, question_order=order)
        db.add(a)
        db.commit()
        db.refresh(a)
    if a.status == AttemptStatus.submitted:
        raise HTTPException(409, "Bạn đã nộp bài")
    service.get_processor(a)
    return _attempt_info(a)


@router.get("/attempts/{attempt_id}/info")
def attempt_info(attempt_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_candidate)):
    return _attempt_info(_own_attempt(db, attempt_id, user, request))


@router.post("/attempts/{attempt_id}/verify-face")
async def verify_face(attempt_id: int, request: Request, file: UploadFile = File(...), db: Session = Depends(get_db),
                      user: User = Depends(require_candidate)):
    a = _own_attempt(db, attempt_id, user, request)
    if not service.analyzer_ready.wait(timeout=60) or service.analyzer is None:
        raise HTTPException(503, f"Mô hình CV chưa sẵn sàng: {service.analyzer_error}")
    img = await read_image(file)
    fa = service.analyzer.face
    faces = fa.detect(img)
    if not faces:
        return {"ok": False, "message": "Không thấy khuôn mặt – hãy nhìn thẳng vào camera, đủ ánh sáng"}
    if len(faces) > 1 and faces[1].score > 0.8:
        return {"ok": False, "message": "Phát hiện nhiều hơn một khuôn mặt"}
    emb = fa.embed(img, faces[0])
    s = get_settings()
    if user.face_embedding is None:
        # Chưa có ảnh tham chiếu do giám thị cung cấp -> đăng ký lần đầu (ghi chú cho giám thị)
        import numpy as np  # noqa: PLC0415

        user.face_embedding = emb.astype(np.float32).tobytes()
        path = s.faces_dir / f"user_{user.id}_self.jpg"
        cv2.imwrite(str(path), img)
        user.face_image = path.name
        a.verified, a.verify_score = True, None
        db.commit()
        p = service.find_processor(a.id)
        if p:
            p.ref_embedding = emb
        return {"ok": True, "self_enrolled": True, "message": "Đã đăng ký khuôn mặt (chưa có ảnh tham chiếu)"}
    import numpy as np  # noqa: PLC0415

    ref = np.frombuffer(user.face_embedding, dtype=np.float32)
    sim = fa.similarity(emb, ref)
    a.verify_score = round(sim, 3)
    a.verified = sim >= s.verify_threshold
    db.commit()
    return {"ok": a.verified, "similarity": round(sim, 3), "threshold": s.verify_threshold,
            "message": "Xác thực thành công" if a.verified else "Khuôn mặt không khớp với ảnh đăng ký"}


@router.put("/attempts/{attempt_id}/desk-line")
def set_desk_line(attempt_id: int, request: Request, body: DeskLineIn, db: Session = Depends(get_db), user: User = Depends(require_candidate)):
    a = _own_attempt(db, attempt_id, user, request)
    a.desk_line = body.desk_line
    db.commit()
    p = service.find_processor(a.id)
    if p:
        p.desk_line = body.desk_line
    return {"desk_line": a.desk_line}


@router.post("/attempts/{attempt_id}/start")
def start_attempt(attempt_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_candidate)):
    a = _own_attempt(db, attempt_id, user, request)
    if a.status == AttemptStatus.submitted:
        raise HTTPException(409, "Bạn đã nộp bài")
    p = service.get_processor(a)
    if a.status != AttemptStatus.in_progress:
        if a.consent_at is None:
            raise HTTPException(400, "CONSENT_REQUIRED")
        if not a.verified:
            raise HTTPException(400, "Chưa xác thực khuôn mặt")
        if not p.connected["main"]:
            raise HTTPException(400, "Chưa kết nối webcam")
        if a.exam.require_side_camera and not p.connected["side"]:
            raise HTTPException(400, "Chưa kết nối camera phụ")
        a.status = AttemptStatus.in_progress
        a.started_at = datetime.now(timezone.utc)
        db.commit()
    p.active = True
    service.emit(a.id, a.exam_id, {"type": "attempt", "attempt_id": a.id, "status": a.status.value})
    return _attempt_info(a)


@router.get("/attempts/{attempt_id}/paper")
def get_paper(attempt_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_candidate)):
    a = _own_attempt(db, attempt_id, user, request)
    if a.status != AttemptStatus.in_progress:
        raise HTTPException(400, "Bài thi chưa bắt đầu hoặc đã kết thúc")
    _check_not_paused(a)
    qmap = {q.id: q for q in a.exam.questions}
    order = [qid for qid in (a.question_order or list(qmap)) if qid in qmap]
    order += [qid for qid in qmap if qid not in order]
    answers = {ans.question_id: ans.choice for ans in a.answers}
    return {
        "questions": [QuestionPublic.model_validate(qmap[q]).model_dump() for q in order],
        "answers": answers,
        "remaining_s": _remaining(a),
    }


@router.put("/attempts/{attempt_id}/answers")
def save_answer(attempt_id: int, request: Request, body: AnswerIn, db: Session = Depends(get_db), user: User = Depends(require_candidate)):
    a = _own_attempt(db, attempt_id, user, request)
    if a.status != AttemptStatus.in_progress:
        raise HTTPException(400, "Không thể lưu đáp án")
    _check_not_paused(a)
    if _remaining(a) <= 0:
        return submit(attempt_id, request, db, user)
    ans = next((x for x in a.answers if x.question_id == body.question_id), None)
    if ans is None:
        a.answers.append(Answer(question_id=body.question_id, choice=body.choice))
    else:
        ans.choice = body.choice
        ans.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True}


@router.post("/attempts/{attempt_id}/submit")
def submit(attempt_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_candidate)):
    a = _own_attempt(db, attempt_id, user, request)
    if a.status == AttemptStatus.submitted:
        return {"submitted": True, "score": a.score}
    qs = a.exam.questions
    answers = {x.question_id: x.choice for x in a.answers}
    correct = sum(1 for q in qs if answers.get(q.id) == q.correct_index)
    now = datetime.now(timezone.utc)
    service.end_attempt(a.id)  # dừng luồng xử lý trước để không còn ghi trạng thái tạm dừng
    db.refresh(a)  # nạp lại từ CSDL -> chỉ gán trường mới (điểm, trạng thái) SAU dòng này
    a.score = round(10.0 * correct / len(qs), 2) if qs else 0.0
    if a.paused_at is not None:  # nộp khi đang dừng -> chốt tổng thời gian dừng
        a.paused_total_s = (a.paused_total_s or 0.0) + max(0.0, (now - as_utc(a.paused_at)).total_seconds())
        a.paused_at = None
    a.status = AttemptStatus.submitted
    a.submitted_at = now
    db.commit()
    service.emit(a.id, a.exam_id, {"type": "attempt", "attempt_id": a.id, "status": "submitted", "score": a.score})
    return {"submitted": True, "score": a.score, "correct": correct, "total": len(qs)}


@router.post("/attempts/{attempt_id}/browser-event")
def browser_event(attempt_id: int, request: Request, body: BrowserEventIn, db: Session = Depends(get_db), user: User = Depends(require_candidate)):
    a = _own_attempt(db, attempt_id, user, request)
    p = service.find_processor(a.id)
    if p and p.active:
        p.engine.instant(body.type, time.time(), body.details)
    return {"ok": True}


@router.post("/candidate/attempts/{attempt_id}/consent")
def give_consent(attempt_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_candidate)):
    """Thí sinh đồng ý cho ghi hình 2 camera và xử lý dữ liệu (bắt buộc trước khi bắt đầu)."""
    a = _own_attempt(db, attempt_id, user, request)
    if a.consent_at is None:
        a.consent_at = datetime.now(timezone.utc)
        db.commit()
    return {"ok": True, "consent_at": a.consent_at,
            "retention_days": get_settings().evidence_retention_days}


@router.post("/attempts/{attempt_id}/audio-profile")
def set_audio_profile(attempt_id: int, request: Request, body: AudioProfileIn, db: Session = Depends(get_db),
                      user: User = Depends(require_candidate)):
    """Hồ sơ hiệu chỉnh âm thanh (client tự đo ở bước kiểm tra thiết bị): `noise_db` khi im lặng 3 s;
    `speech_db` (mức giọng đọc nhỏ) không bắt buộc — thiếu thì dùng mức mặc định. Server kẹp về khoảng
    hợp lý rồi lưu; trả về ngưỡng sẽ áp dụng."""
    a = _own_attempt(db, attempt_id, user, request)
    if a.status == AttemptStatus.submitted:
        raise HTTPException(409, "Bạn đã nộp bài")
    speech = body.speech_db if body.speech_db is not None else DEFAULT_SPEECH_DB
    prof, clamped = clamp_profile(body.noise_db, speech)
    a.audio_profile = {"noise_db": prof.noise_db, "speech_db": prof.speech_db,
                       "raw": {"noise_db": round(body.noise_db, 1),
                               "speech_db": None if body.speech_db is None else round(body.speech_db, 1)},
                       "clamped": clamped, "at": datetime.now(timezone.utc).isoformat()}
    db.commit()
    p = service.find_processor(a.id)
    if p:
        p.set_audio_profile(prof)
    return {"ok": True, "clamped": clamped, **prof.to_dict()}


@router.post("/candidate/attempts/{attempt_id}/ws-ticket")
def ws_ticket(attempt_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_candidate)):
    """Vé dùng một lần (60 s) để mở WS camera chính hoặc camera phụ USB `?ticket=` — đã qua kiểm tra SEB."""
    a = _own_attempt(db, attempt_id, user, request)
    if a.status == AttemptStatus.submitted:
        raise HTTPException(409, "Bạn đã nộp bài")
    s = get_settings()
    return {"ticket": seb.tickets.issue(a.id, user.id, s.ws_ticket_ttl_s), "expires_in": s.ws_ticket_ttl_s}


# ---------------------------------------------------------------- điện thoại (camera phụ)
def _phone_attempt(db: Session, attempt_id: int, t: str) -> Attempt:
    a = db.get(Attempt, attempt_id)
    if not a or not secrets.compare_digest(a.phone_token, t):
        raise HTTPException(404, "Mã QR không hợp lệ")
    return a


@router.get("/phone/{attempt_id}/info")
def phone_info(attempt_id: int, t: str, db: Session = Depends(get_db)):
    a = _phone_attempt(db, attempt_id, t)
    return {"attempt_id": a.id, "desk_line": a.desk_line, "status": a.status.value}


@router.put("/phone/{attempt_id}/desk-line")
def phone_desk_line(attempt_id: int, t: str, body: DeskLineIn, db: Session = Depends(get_db)):
    a = _phone_attempt(db, attempt_id, t)
    a.desk_line = body.desk_line
    db.commit()
    p = service.find_processor(a.id)
    if p:
        p.desk_line = body.desk_line
    return {"desk_line": a.desk_line}
