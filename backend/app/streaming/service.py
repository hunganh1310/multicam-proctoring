"""Dịch vụ trung tâm: quản lý các AttemptProcessor và kết nối WebSocket của giám thị/thí sinh."""
from __future__ import annotations

import asyncio
import json
import logging
import struct
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone

import numpy as np
from fastapi import WebSocket

from ..config import get_settings
from ..cv.analyzer import Analyzer, Schedule
from ..db import SessionLocal
from ..models import Attempt, AttemptStatus, Event, EventStatus
from ..risk.engine import Alert, RiskEngine
from .processor import AttemptProcessor
from .sync import CAMERAS

log = logging.getLogger(__name__)

# Gói ảnh xem trực tiếp gửi cho giám thị: attempt_id uint32 | camera uint8 | JPEG
LIVE_HEADER = struct.Struct("<IB")


@dataclass(eq=False)
class ProctorClient:
    ws: WebSocket
    user_id: int
    subscriptions: set[int] = field(default_factory=set)   # attempt xem ảnh trực tiếp
    full_rate: set[int] = field(default_factory=set)        # attempt xem ở tốc độ cao


class ProctorService:
    def __init__(self) -> None:
        self.s = get_settings()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.analyzer: Analyzer | None = None
        self.analyzer_error: str | None = None
        self.analyzer_ready = threading.Event()
        self.processors: dict[int, AttemptProcessor] = {}
        self.proctors: set[ProctorClient] = set()
        self.candidates: dict[int, set[WebSocket]] = {}
        self.side_conns: dict[int, WebSocket] = {}  # kết nối camera phụ đang dùng của mỗi lượt thi
        self._lock = threading.Lock()
        self._live_task: asyncio.Task | None = None

    # ------------------------------------------------------------------
    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        threading.Thread(target=self._load_models, daemon=True).start()
        self._live_task = loop.create_task(self._live_preview_loop())

    def _load_models(self) -> None:
        s = self.s
        try:
            self.analyzer = Analyzer.load(
                s.models_dir, s.yolo_model, s.yolo_conf, s.device,
                Schedule(s.face_every, s.headpose_every, s.hands_every, s.yolo_every),
            )
            log.info("Đã nạp xong các mô hình CV")
        except Exception as e:  # thiếu file mô hình,...
            self.analyzer_error = str(e)
            log.exception("Không nạp được mô hình CV – chạy scripts/download_models.py")
        finally:
            self.analyzer_ready.set()
            for p in self.processors.values():
                p.analyzer = self.analyzer

    def shutdown(self) -> None:
        for p in list(self.processors.values()):
            p.stop()

    # ------------------------------------------------------------------
    def get_processor(self, attempt: Attempt) -> AttemptProcessor:
        with self._lock:
            p = self.processors.get(attempt.id)
            if p is None:
                ref = np.frombuffer(attempt.user.face_embedding, dtype=np.float32) if attempt.user.face_embedding else None
                pa = attempt.paused_at
                if pa is not None and pa.tzinfo is None:
                    pa = pa.replace(tzinfo=timezone.utc)
                p = AttemptProcessor(
                    attempt.id,
                    self.s,
                    self.analyzer,
                    ref_embedding=ref,
                    desk_line=attempt.desk_line,
                    record_raw=attempt.exam.record_raw,
                    emit=lambda msg, aid=attempt.id, eid=attempt.exam_id: self.emit(aid, eid, msg),
                    persist_alert=lambda a, snap, aid=attempt.id: self._persist_alert(aid, a, snap),
                    persist_update=self._persist_update,
                    audio_profile=attempt.audio_profile,
                    pause_state=(pa.timestamp() if pa else None, attempt.paused_total_s or 0.0, attempt.pause_count or 0),
                    persist_pause=lambda st, aid=attempt.id: self._persist_pause(aid, st),
                    notify_candidate=lambda msg, aid=attempt.id: self.notify_candidate(aid, msg),
                )
                # Server vừa khởi động lại giữa giờ thi: lượt đang làm bài phải được giám sát tiếp ngay khi
                # camera nối lại (trang thi không gọi /start lần nữa).
                p.active = attempt.status == AttemptStatus.in_progress
                p.start()
                self.processors[attempt.id] = p
            return p

    def find_processor(self, attempt_id: int) -> AttemptProcessor | None:
        return self.processors.get(attempt_id)

    def end_attempt(self, attempt_id: int) -> None:
        with self._lock:
            p = self.processors.pop(attempt_id, None)
        if p:
            p.active = False
            p.stop()

    # ------------------------------------------------------------------
    def _persist_alert(self, attempt_id: int, a: Alert, snap: str | None) -> int | None:
        with SessionLocal() as db:
            ev = Event(
                attempt_id=attempt_id,
                type=a.type,
                severity=a.severity,
                score=a.score,
                start_ts=a.start_ts,
                end_ts=a.end_ts,
                alert_ts=a.alert_ts,
                cameras=a.cameras,
                confirmed_multi_view=a.multi_view,
                details={"tier": a.tier, **{k: v for k, v in a.details.items() if k != "evidence"},
                         "evidence": {k: v for k, v in a.details.get("evidence", {}).items()}},
                evidence_image=snap,
            )
            db.add(ev)
            db.flush()
            att = db.get(Attempt, attempt_id)
            if att:
                att.risk_score = self._risk_from_db(db, attempt_id, extra=a.score)
            db.commit()
            return ev.id

    def _persist_update(self, a: Alert) -> None:
        if a.db_id is None:
            return
        with SessionLocal() as db:
            ev = db.get(Event, a.db_id)
            if not ev:
                return
            ev.end_ts = a.end_ts
            ev.cameras = a.cameras
            if a.details.get("clip"):
                ev.evidence_clip = a.details["clip"]
            if a.details.get("audio"):
                ev.evidence_audio = a.details["audio"]
            db.commit()

    @staticmethod
    def _persist_pause(attempt_id: int, st: dict) -> None:
        """Lưu trạng thái tạm dừng (gọi từ luồng xử lý — Session riêng)."""
        with SessionLocal() as db:
            att = db.get(Attempt, attempt_id)
            if not att or att.status != AttemptStatus.in_progress:
                return
            pa = st.get("paused_at")
            att.paused_at = datetime.fromtimestamp(pa, timezone.utc) if pa else None
            att.paused_total_s = float(st.get("paused_total_s") or 0.0)
            att.pause_count = int(st.get("pause_count") or 0)
            db.commit()

    @staticmethod
    def _risk_from_db(db, attempt_id: int, extra: float = 0.0) -> float:
        """Điểm rủi ro = tổng điểm các sự kiện chưa bị bác bỏ (tối đa 100).

        Sự kiện vừa thêm đã được flush nên đã nằm trong truy vấn; `extra` giữ để tương thích."""
        evs = db.query(Event).filter(Event.attempt_id == attempt_id, Event.status != EventStatus.dismissed).all()
        return round(min(100.0, sum(e.score for e in evs)), 1)

    def recompute_risk(self, db, attempt_id: int) -> float:
        att = db.get(Attempt, attempt_id)
        r = self._risk_from_db(db, attempt_id)
        if att:
            att.risk_score = r
        return r

    # ------------------------------------------------------------------
    def emit(self, attempt_id: int, exam_id: int, msg: dict) -> None:
        """Gọi được từ luồng bất kỳ; chuyển về event loop để gửi."""
        if self.loop is None:
            return
        msg.setdefault("exam_id", exam_id)
        self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._broadcast(attempt_id, msg)))

    def notify_candidate(self, attempt_id: int, msg: dict) -> None:
        """Gửi thông điệp cho WS camera chính của thí sinh (gọi được từ luồng bất kỳ)."""
        if self.loop is None:
            return
        self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._send_candidate(attempt_id, msg)))

    async def _send_candidate(self, attempt_id: int, msg: dict) -> None:
        text = json.dumps(msg, default=str)
        for ws in list(self.candidates.get(attempt_id, ())):
            try:
                await ws.send_text(text)
            except Exception:
                self.candidates.get(attempt_id, set()).discard(ws)

    async def _broadcast(self, attempt_id: int, msg: dict) -> None:
        text = json.dumps(msg, default=str)
        dead = []
        for c in list(self.proctors):
            try:
                await c.ws.send_text(text)
            except Exception:
                dead.append(c)
        for c in dead:
            self.proctors.discard(c)
        # Thí sinh chỉ nhận nhắc nhở ở mức chung, không lộ chi tiết luật
        if msg["type"] == "alert":
            note = {"type": "warning",
                    "message": "Hệ thống ghi nhận một hành vi bất thường. Hãy giữ tư thế làm bài và tuân thủ quy chế."}
            for ws in list(self.candidates.get(attempt_id, ())):
                try:
                    await ws.send_text(json.dumps(note))
                except Exception:
                    self.candidates.get(attempt_id, set()).discard(ws)

    async def _live_preview_loop(self) -> None:
        """Gửi ảnh mới nhất của các camera đang được giám thị theo dõi."""
        tick = 0
        last_sent: dict[tuple[int, int, str], int] = {}
        while True:
            await asyncio.sleep(0.2)
            tick += 1
            for c in list(self.proctors):
                for aid in list(c.subscriptions):
                    if aid not in c.full_rate and tick % 5:  # lưới tổng quan: 1 fps
                        continue
                    p = self.processors.get(aid)
                    if not p:
                        continue
                    for ci, cam in enumerate(CAMERAS):
                        f = p.buffers[cam].latest()
                        key = (id(c), aid, cam)
                        if f is None or last_sent.get(key) == f.seq:
                            continue
                        last_sent[key] = f.seq
                        try:
                            await c.ws.send_bytes(LIVE_HEADER.pack(aid, ci) + f.jpeg)
                        except Exception:
                            self.proctors.discard(c)
                            break


service = ProctorService()
__all__ = ["service", "ProctorService", "ProctorClient", "RiskEngine"]
