"""Dịch vụ trung tâm: quản lý các AttemptProcessor và kết nối WebSocket của giám thị/thí sinh."""
from __future__ import annotations

import asyncio
import json
import logging
import struct
import threading
import time
from datetime import datetime, timezone

import numpy as np
from fastapi import WebSocket

from ..config import get_settings
from ..cv.analyzer import Analyzer, Schedule
from ..db import SessionLocal
from ..models import Attempt, AttemptStatus, Event, EventStatus
from ..risk.engine import Alert, RiskEngine
from ..utils import remaining_seconds
from .outbox import ProctorClient
from .pause import PauseState
from .processor import AttemptProcessor
from .sync import CAMERAS

log = logging.getLogger(__name__)

# Gói ảnh xem trực tiếp gửi cho giám thị: attempt_id uint32 | camera uint8 | JPEG
LIVE_HEADER = struct.Struct("<IB")
# Loại thông điệp chỉ có ý nghĩa với người đang xem trực tiếp lượt thi (có trong `subscribe`)
LIVE_ONLY = ("status", "camera", "verify")
# Phần của `status` mà lưới giám sát cần; trang chi tiết (full_rate) nhận đủ
GRID_STATUS = {"type", "attempt_id", "exam_id", "active", "side_source", "net", "live", "paused", "pause_count",
               "pause_reason", "pause_reasons", "pause_manual", "paused_total_s", "devices"}
CLOSE_SEND_TIMEOUT_S = 5.0   # chờ gửi thông điệp cuối cho thí sinh trước khi đóng kết nối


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
        # Kết nối đang dùng của mỗi camera mỗi lượt thi; kết nối mới thay kết nối cũ
        self.main_conns: dict[int, WebSocket] = {}
        self.side_conns: dict[int, WebSocket] = {}
        self._lock = threading.Lock()
        # Bắt đầu làm bài / nộp bài / đình chỉ loại trừ lẫn nhau (lấy khoá này TRƯỚC `_lock`)
        self.finish_lock = threading.Lock()
        self._closing: set[asyncio.Task] = set()  # giữ tham chiếu để task đóng kết nối không bị thu gom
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
                Schedule(s.face_every, s.headpose_every, s.hands_every, s.yolo_every, s.face_side_every),
            )
            log.info("Đã nạp xong các mô hình CV")
        except Exception as e:  # thiếu file mô hình,...
            self.analyzer_error = str(e)
            log.exception("Không nạp được mô hình CV – chạy scripts/download_models.py")
        finally:
            self.analyzer_ready.set()
            for p in list(self.processors.values()):
                p.analyzer = self.analyzer

    def shutdown(self) -> None:
        for p in list(self.processors.values()):
            p.stop()
        self.processors.clear()

    def restore_active(self) -> None:
        """Khi server khởi động: giám sát tiếp các lượt thi đang làm còn giờ, kể cả khi camera không nối lại
        (không có bộ xử lý thì không ai tự tạm dừng bài thi)."""
        with SessionLocal() as db:
            for a in db.query(Attempt).filter(Attempt.status == AttemptStatus.in_progress):
                if remaining_seconds(a.exam.duration_min * 60.0, a.started_at, datetime.now(timezone.utc),
                                     a.paused_total_s or 0.0, a.paused_at) > 0:
                    self.get_processor(a)

    # ------------------------------------------------------------------
    def get_processor(self, attempt: Attempt) -> AttemptProcessor | None:
        """Bộ xử lý của lượt thi, tạo mới nếu chưa có. None nếu lượt thi đã kết thúc hoặc đã bị xoá."""
        with self._lock:
            p = self.processors.get(attempt.id)
            if p is None:
                # Đọc lại từ CSDL: `attempt` có thể được nạp trước khi giám thị tạm dừng / dừng hẳn bài thi
                with SessionLocal() as db:
                    fresh = db.get(Attempt, attempt.id)
                if fresh is None or fresh.status == AttemptStatus.submitted:
                    return None
                ref = np.frombuffer(attempt.user.face_embedding, dtype=np.float32) if attempt.user.face_embedding else None
                p = AttemptProcessor(
                    attempt.id,
                    self.s,
                    self.analyzer,
                    ref_embedding=ref,
                    record_raw=attempt.exam.record_raw,
                    emit=lambda msg, aid=attempt.id, eid=attempt.exam_id: self.emit(aid, eid, msg),
                    persist_alert=lambda a, snap, aid=attempt.id: self._persist_alert(aid, a, snap),
                    persist_update=self._persist_update,
                    audio_profile=attempt.audio_profile,
                    pause=PauseState.from_attempt(fresh),
                    require_side=attempt.exam.require_side_camera,
                    persist_pause=lambda st, aid=attempt.id: self._persist_pause(aid, st),
                    notify_candidate=lambda msg, aid=attempt.id: self.notify_candidate(aid, msg),
                )
                # Server vừa khởi động lại giữa giờ thi: lượt đang làm bài phải được giám sát tiếp ngay khi
                # camera nối lại (trang thi không gọi /start lần nữa).
                p.active = fresh.status == AttemptStatus.in_progress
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

    def proctor_pause(self, attempt_id: int) -> bool:
        """Giám thị tạm dừng bài thi. False nếu đang dừng thủ công sẵn. Nơi gọi giữ `finish_lock`."""
        return self._proctor_change(attempt_id, pausing=True)

    def proctor_resume(self, attempt_id: int) -> bool:
        """Giám thị cho tiếp tục. False nếu không đang dừng. Nơi gọi giữ `finish_lock`."""
        return self._proctor_change(attempt_id, pausing=False)

    def _proctor_change(self, attempt_id: int, pausing: bool) -> bool:
        with self._lock:  # giữ khoá: không cho tạo bộ xử lý mới từ trạng thái dừng sắp cũ
            p = self.processors.get(attempt_id)
            if p is None:
                return self._change_pause_in_db(attempt_id, pausing)
        return p.proctor_pause() if pausing else p.proctor_resume()

    def _change_pause_in_db(self, attempt_id: int, pausing: bool) -> bool:
        """Không có bộ xử lý đang chạy: cập nhật CSDL trực tiếp rồi báo hai phía."""
        now = time.time()
        with SessionLocal() as db:
            a = db.get(Attempt, attempt_id)
            st = PauseState.from_attempt(a)
            if not (st.proctor_pause(now) if pausing else st.clear(now)):
                return False
            st.save_to(a)
            db.commit()
            exam_id = a.exam_id
        msg = st.message("" if pausing else "proctor")
        self.notify_candidate(attempt_id, msg)
        self.emit(attempt_id, exam_id, {**msg, "attempt_id": attempt_id, "paused_total_s": round(st.total_s, 1)})
        return True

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
    def _persist_pause(attempt_id: int, st: PauseState) -> None:
        """Lưu trạng thái tạm dừng (gọi từ luồng xử lý — Session riêng)."""
        with SessionLocal() as db:
            att = db.get(Attempt, attempt_id)
            if not att or att.status != AttemptStatus.in_progress:
                return
            st.save_to(att)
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
        self.loop.call_soon_threadsafe(self._broadcast, attempt_id, msg)

    def notify_candidate(self, attempt_id: int, msg: dict) -> None:
        """Gửi thông điệp cho WS camera chính của thí sinh (gọi được từ luồng bất kỳ)."""
        if self.loop is None:
            return
        self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._send_candidate(attempt_id, msg)))

    def close_cameras(self, attempt_id: int, msg: dict, code: int) -> None:
        """Gửi `msg` cho WS camera chính rồi đóng cả hai camera bằng `code` (gọi được từ luồng bất kỳ).

        Chạy nền trên event loop: kết nối nửa mở không làm treo request của giám thị."""
        if self.loop is None:
            return

        def run() -> None:
            text = json.dumps(msg, default=str)
            conns = [(ws, text) for ws in self.candidates.pop(attempt_id, ())]
            self.main_conns.pop(attempt_id, None)
            side = self.side_conns.pop(attempt_id, None)
            if side is not None:
                conns.append((side, None))
            for ws, t in conns:
                task = asyncio.ensure_future(self._send_and_close(ws, t, code))
                self._closing.add(task)
                task.add_done_callback(self._closing.discard)
        self.loop.call_soon_threadsafe(run)

    def close_side(self, attempt_id: int, code: int) -> None:
        """Đóng camera phụ khi thí sinh tự nộp bài: điện thoại chỉ biết bài đã kết thúc qua mã đóng, nếu không
        sẽ quay và gửi hình mãi. Camera chính do chính trang thi tắt."""
        if self.loop is None:
            return

        def run() -> None:
            side = self.side_conns.pop(attempt_id, None)
            if side is not None:
                task = asyncio.ensure_future(self._send_and_close(side, None, code))
                self._closing.add(task)
                task.add_done_callback(self._closing.discard)
        self.loop.call_soon_threadsafe(run)

    @staticmethod
    async def _send_and_close(ws: WebSocket, text: str | None, code: int) -> None:
        try:
            if text is not None:
                await asyncio.wait_for(ws.send_text(text), CLOSE_SEND_TIMEOUT_S)
        except Exception:  # noqa: BLE001 - kết nối đã chết hoặc nghẽn: vẫn phải đóng
            log.debug("Không gửi được thông điệp trước khi đóng camera", exc_info=True)
        try:
            await ws.close(code=code)
        except Exception:  # noqa: BLE001 - kết nối đã đóng
            pass

    async def _send_candidate(self, attempt_id: int, msg: dict) -> None:
        text = json.dumps(msg, default=str)
        for ws in list(self.candidates.get(attempt_id, ())):
            try:
                await ws.send_text(text)
            except Exception:
                self.candidates.get(attempt_id, set()).discard(ws)

    def _broadcast(self, attempt_id: int, msg: dict) -> None:
        """Xếp hàng cho từng giám thị (không chờ mạng của ai). Chạy trong event loop."""
        kind = msg["type"]
        full = json.dumps(msg, default=str)
        slim: str | None = None
        for c in list(self.proctors):
            if kind in LIVE_ONLY:  # trạng thái mỗi giây: chỉ gửi cho người đang xem lượt thi này
                if attempt_id not in c.subscriptions:
                    continue
                if kind == "status" and c.acks and attempt_id not in c.full_rate:  # giao diện cũ vẫn cần bản đầy đủ
                    if slim is None:
                        slim = json.dumps({k: v for k, v in msg.items() if k in GRID_STATUS}, default=str)
                    c.send_text(slim, key=attempt_id)
                    continue
            c.send_text(full, key=attempt_id if kind == "status" else None)
        # Thí sinh chỉ nhận nhắc nhở ở mức chung, không lộ chi tiết luật
        if kind == "alert":
            asyncio.ensure_future(self._send_candidate(attempt_id, {
                "type": "warning",
                "message": "Hệ thống ghi nhận một hành vi bất thường. Hãy giữ tư thế làm bài và tuân thủ quy chế."}))

    async def _live_preview_loop(self) -> None:
        """Đưa khung mới nhất của các camera đang được theo dõi vào hàng gửi của từng giám thị."""
        tick = 0
        while True:
            await asyncio.sleep(0.2)
            tick += 1
            for c in list(self.proctors):
                try:
                    await self._offer_frames(c, tick)
                except Exception:  # noqa: BLE001 - một khung lỗi không được làm dừng hình của mọi giám thị
                    log.exception("Lỗi khi gửi hình trực tiếp")

    async def _offer_frames(self, c: ProctorClient, tick: int) -> None:
        for aid in list(c.subscriptions):
            full = aid in c.full_rate
            if not full and tick % 5:  # lưới tổng quan: 1 fps, ảnh thu nhỏ
                continue
            p = self.processors.get(aid)
            if not p:
                continue
            for ci, cam in enumerate(CAMERAS):
                f = p.buffers[cam].latest()
                if f is None or c.offered.get((aid, ci)) == f.ts:
                    continue
                data = f.jpeg if full else await asyncio.to_thread(f.thumbnail)
                if aid not in c.subscriptions:  # đổi trang trong lúc chờ
                    break
                c.offered[(aid, ci)] = f.ts
                c.offer_frame((aid, ci), LIVE_HEADER.pack(aid, ci) + data)


service = ProctorService()
__all__ = ["service", "ProctorService", "ProctorClient", "RiskEngine"]
