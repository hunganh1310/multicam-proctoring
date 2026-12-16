"""Hàm dùng chung cho các router."""
from __future__ import annotations

import cv2
import numpy as np
from fastapi import HTTPException, UploadFile

from ..models import Attempt, Event, EventStatus
from ..risk.rules import label_of
from ..schemas import AttemptOut, EventOut


async def read_image(file: UploadFile) -> np.ndarray:
    data = await file.read()
    if len(data) > 8 * 1024 * 1024:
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
    return cls(
        id=a.id,
        exam_id=a.exam_id,
        user_id=a.user_id,
        username=a.user.username,
        full_name=a.user.full_name,
        status=a.status.value,
        verified=a.verified,
        verify_score=a.verify_score,
        desk_line=a.desk_line,
        consent_at=a.consent_at,
        started_at=a.started_at,
        submitted_at=a.submitted_at,
        score=a.score,
        risk_score=a.risk_score,
        paused=a.paused_at is not None,
        pause_count=a.pause_count or 0,
        paused_total_s=round(a.paused_total_s or 0.0, 1),
        n_events=len(a.events),
        n_open_events=sum(1 for e in a.events if e.status == EventStatus.open),
        alert_level=alert_level(a),
        **extra,
    )


def alert_level(a: Attempt) -> str:
    """Đèn tín hiệu từ các cảnh báo chưa duyệt: red (có mức cao) / yellow (có mức khác) / green."""
    open_sev = {e.severity for e in a.events if e.status == EventStatus.open}
    if "high" in open_sev:
        return "red"
    return "yellow" if open_sev else "green"
