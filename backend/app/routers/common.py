"""Hàm dùng chung cho các router."""
from __future__ import annotations

from datetime import datetime, timezone

import cv2
import numpy as np
from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..models import Answer, Attempt, AttemptStatus, Event, EventStatus
from ..risk.rules import label_of
from ..schemas import AttemptOut, EventOut
from ..streaming.pause import PauseState
from ..streaming.service import service


MAX_IMAGE_BYTES = 8 * 1024 * 1024


def face_analyzer():
    """Bộ nhận diện khuôn mặt; 503 ngay khi mô hình chưa nạp xong (không giữ request để chờ)."""
    if service.analyzer is None:
        if service.analyzer_error:
            raise HTTPException(503, f"Không nạp được mô hình nhận diện: {service.analyzer_error}")
        raise HTTPException(503, "Hệ thống đang khởi động, hãy thử lại sau ít giây", headers={"Retry-After": "5"})
    return service.analyzer.face


def read_image(file: UploadFile) -> np.ndarray:
    """Đọc và giải mã ảnh tải lên. Chỉ gọi từ endpoint `def` (chạy ở luồng riêng), không gọi trên event loop."""
    data = file.file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "Ảnh quá lớn")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(400, "Không đọc được ảnh")
    return img


def event_out(e: Event) -> EventOut:
    out = EventOut.model_validate(e)
    out.label = label_of(e.type)
    out.status = e.status.value
    return out


def attempt_out(a: Attempt, cls=AttemptOut, **extra):
    pause = PauseState.from_attempt(a)
    return cls(
        id=a.id,
        exam_id=a.exam_id,
        user_id=a.user_id,
        username=a.user.username,
        full_name=a.user.full_name,
        status=a.status.value,
        verified=a.verified,
        verify_score=a.verify_score,
        consent_at=a.consent_at,
        started_at=a.started_at,
        submitted_at=a.submitted_at,
        score=a.score,
        terminated=a.terminated,
        terminate_reason=a.terminate_reason,
        terminated_at=a.terminated_at,
        risk_score=a.risk_score,
        paused=pause.paused,
        pause_reason=pause.reason,
        pause_manual=pause.manual,
        pause_count=pause.count,
        paused_total_s=round(pause.total_s, 1),
        n_events=len(a.events),
        n_open_events=sum(1 for e in a.events if e.status == EventStatus.open),
        alert_level=alert_level(a),
        **extra,
    )


def finish_attempt(db: Session, a: Attempt, *, terminated_by: int | None = None,
                   terminate_reason: str | None = None) -> tuple[int, int] | None:
    """Kết thúc lượt thi, dùng chung cho nộp bài và đình chỉ (`terminated_by` = id giám thị).

    Trả về (số câu đúng, tổng số câu); None nếu lượt thi đã kết thúc từ trước."""
    with service.finish_lock:
        service.end_attempt(a.id)  # dừng luồng xử lý trước để không còn ghi trạng thái tạm dừng
        db.refresh(a)  # nạp lại từ CSDL -> chỉ gán trường mới (điểm, trạng thái) SAU dòng này
        if a.status == AttemptStatus.submitted:
            return None
        qs = a.exam.questions
        answers = {qid: choice for qid, choice in
                   db.query(Answer.question_id, Answer.choice).filter(Answer.attempt_id == a.id)}
        correct = sum(1 for q in qs if answers.get(q.id) == q.correct_index)
        now = datetime.now(timezone.utc)
        a.score = round(10.0 * correct / len(qs), 2) if qs else 0.0
        pause = PauseState.from_attempt(a)
        if pause.clear(now.timestamp()):  # kết thúc khi đang dừng -> chốt tổng thời gian dừng
            pause.save_to(a)
        a.status = AttemptStatus.submitted
        a.submitted_at = now
        if terminated_by is not None:
            a.terminated_at, a.terminated_by, a.terminate_reason = now, terminated_by, terminate_reason
        db.commit()
        service.end_attempt(a.id)  # camera kịp nối lại ngay trước commit có thể đã tạo bộ xử lý mới
    msg = {"type": "attempt", "attempt_id": a.id, "status": "submitted", "score": a.score}
    if a.terminated:
        msg["terminated"] = True
    service.emit(a.id, a.exam_id, msg)
    return correct, len(qs)


def alert_level(a: Attempt) -> str:
    """Đèn tín hiệu từ các cảnh báo chưa duyệt: red (có mức cao) / yellow (có mức khác) / green."""
    open_sev = {e.severity for e in a.events if e.status == EventStatus.open}
    if "high" in open_sev:
        return "red"
    return "yellow" if open_sev else "green"
