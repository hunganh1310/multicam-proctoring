"""Bộ xử lý cho một lượt thi: nhận khung hình, đồng bộ, chạy pipeline CV và risk engine."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

import numpy as np

from ..config import Settings
from ..cv.analyzer import Analyzer
from ..cv.types import CameraObservation
from ..evidence.recorder import EvidenceRecorder, RawRecorder
from ..risk.engine import Alert, RiskEngine
from ..risk.rules import label_of
from .frames import Frame, RingBuffer
from .sync import CAMERAS, MAIN, SIDE, FrameSynchronizer

log = logging.getLogger(__name__)


class AttemptProcessor:
    def __init__(
        self,
        attempt_id: int,
        settings: Settings,
        analyzer: Analyzer | None,
        *,
        ref_embedding: np.ndarray | None = None,
        desk_line: float = 0.62,
        record_raw: bool = False,
        emit: Callable[[dict], None] | None = None,
        persist_alert: Callable[[Alert, str | None], int | None] | None = None,
        persist_update: Callable[[Alert], None] | None = None,
    ) -> None:
        self.attempt_id = attempt_id
        self.s = settings
        self.analyzer = analyzer
        self.ref_embedding = ref_embedding
        self.desk_line = desk_line
        self.emit = emit or (lambda m: None)
        self.persist_alert = persist_alert
        self.persist_update = persist_update
        self.buffers = {c: RingBuffer(settings.ring_seconds) for c in CAMERAS}
        self.sync = FrameSynchronizer(self.buffers, settings.sync_tolerance_ms / 1000.0)
        self.engine = RiskEngine(
            on_alert=self._on_alert, on_end=self._on_end, verify_threshold=settings.verify_threshold
        )
        self.evidence = EvidenceRecorder(
            settings.evidence_dir, attempt_id, settings.clip_before_s, settings.clip_after_s, settings.clip_fps
        )
        self.raw = RawRecorder(settings.recordings_dir, attempt_id) if record_raw else None
        self.connected: dict[str, bool] = {c: False for c in CAMERAS}
        self._lost_flag: dict[str, bool] = {c: False for c in CAMERAS}
        self.active = False            # chỉ phân tích khi đang làm bài
        self.tick = 0
        self.last_obs: dict[str, CameraObservation] = {}
        self.last_latency_ms = 0.0
        self._last_verify = 0.0
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._last_status_emit = 0.0

    # ------------------------------------------------------------------
    def push_frame(self, f: Frame) -> None:
        self.buffers[f.camera].push(f)
        if self.raw is not None and self.active:
            self.raw.write(f)

    def set_connected(self, cam: str, ok: bool) -> None:
        self.connected[cam] = ok
        if ok:
            self._lost_flag[cam] = False
        elif self.active and not self._lost_flag[cam]:
            self._lost_flag[cam] = True
            self.engine.instant("CAMERA_LOST", time.time(), {"camera": cam, "reason": "disconnect"}, cameras=[cam])
        self.emit({"type": "camera", "attempt_id": self.attempt_id, "camera": cam, "connected": ok})

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name=f"attempt-{self.attempt_id}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.engine.flush()
        if self.raw:
            self.raw.close()

    # ------------------------------------------------------------------
    def _loop(self) -> None:
        period = 1.0 / self.s.pipeline_hz
        while not self._stop.is_set():
            t0 = time.perf_counter()
            try:
                if self.active:
                    self.step(time.time())
                else:
                    self._emit_status(time.time())
            except Exception:
                log.exception("pipeline lỗi (attempt %s)", self.attempt_id)
            dt = time.perf_counter() - t0
            self._stop.wait(max(0.005, period - dt))

    def step(self, now: float, synced=None) -> dict[str, CameraObservation] | None:
        """Một vòng xử lý. `synced` được truyền vào khi phát lại offline."""
        self._check_lost(now)
        if synced is None:
            synced = self.sync.latest(require_new=True)
        if synced is None:
            self._emit_status(now)
            return None
        verify_ref = None
        if self.ref_embedding is not None and now - self._last_verify >= self.s.verify_interval_s:
            verify_ref = self.ref_embedding
        obs = (
            self.analyzer.analyze(synced, self.tick, self.last_obs, verify_ref=verify_ref, desk_line=self.desk_line)
            if self.analyzer
            else {}
        )
        self.tick += 1
        if verify_ref is not None:
            sim = obs.get(MAIN).identity_sim if obs.get(MAIN) else None
            if sim is not None:
                self._last_verify = now
                self.emit({"type": "verify", "attempt_id": self.attempt_id, "similarity": round(sim, 3)})
                self.engine.verification(synced.ts, sim)
        self.engine.update(synced.ts, obs)
        self.last_obs = obs
        self.last_latency_ms = (time.time() - synced.ts) * 1000.0 if synced.ts > 1e9 else 0.0
        self._emit_status(now)
        return obs

    def _check_lost(self, now: float) -> None:
        for cam in CAMERAS:
            f = self.buffers[cam].latest()
            if f is None or not self.connected[cam]:
                continue
            if (now - f.recv_ts) * 1000 > self.s.stale_ms and not self._lost_flag[cam]:
                self._lost_flag[cam] = True
                self.engine.instant("CAMERA_LOST", now, {"camera": cam}, cameras=[cam])
            elif (now - f.recv_ts) * 1000 <= self.s.stale_ms:
                self._lost_flag[cam] = False

    # ------------------------------------------------------------------
    def _on_alert(self, a: Alert) -> None:
        name = f"ev_{int(a.alert_ts * 1000)}_{a.type.lower()}"
        frames = self.sync.at(a.alert_ts).frames if a.tier != "instant" else {c: self.buffers[c].latest() for c in CAMERAS}
        snap = None
        try:
            if any(frames.values()):
                snap = self.evidence.snapshot(name, frames, self.last_obs, self.desk_line)
        except Exception:
            log.exception("lưu ảnh bằng chứng thất bại")
        if self.persist_alert:
            a.db_id = self.persist_alert(a, snap)
        msg = {
            "type": "alert",
            "attempt_id": self.attempt_id,
            "event_id": a.db_id,
            "event_type": a.type,
            "label": label_of(a.type),
            "severity": a.severity,
            "score": a.score,
            "multi_view": a.multi_view,
            "tier": a.tier,
            "cameras": a.cameras,
            "start_ts": a.start_ts,
            "alert_ts": a.alert_ts,
            "evidence_image": snap,
            "risk": self.engine.risk_score(self.engine.alerts),
        }
        self.emit(msg)
        if a.tier != "instant" or a.type == "IDENTITY_MISMATCH":
            def done(rel: str | None, a=a):
                if self.persist_update and rel:
                    a.details["clip"] = rel
                    self.persist_update(a)
                self.emit({"type": "evidence", "attempt_id": self.attempt_id, "event_id": a.db_id, "clip": rel})
            self.evidence.schedule_clip(name, self.buffers, a.alert_ts, a.start_ts, done)

    def _on_end(self, a: Alert) -> None:
        if self.persist_update:
            self.persist_update(a)
        self.emit({"type": "alert_end", "attempt_id": self.attempt_id, "event_id": a.db_id, "end_ts": a.end_ts})

    # ------------------------------------------------------------------
    def status(self) -> dict:
        feats = {c: {k: v for k, v in o.feats.items() if k != "image_diag"} for c, o in self.last_obs.items() if o.available}
        return {
            "attempt_id": self.attempt_id,
            "active": self.active,
            "desk_line": self.desk_line,
            "connected": self.connected,
            "fps": {c: round(b.fps(), 1) for c, b in self.buffers.items()},
            "skew": self.sync.skew_stats(),
            "live": self.engine.live_status(),
            "risk": self.engine.risk_score(self.engine.alerts),
            "latency_ms": round(self.last_latency_ms, 1),
            "features": feats,
            "baseline": {"yaw": self.engine.ctx.base_yaw, "pitch": self.engine.ctx.base_pitch},
        }

    def _emit_status(self, now: float) -> None:
        if now - self._last_status_emit >= 1.0:
            self._last_status_emit = now
            self.emit({"type": "status", **self.status()})


__all__ = ["AttemptProcessor", "MAIN", "SIDE"]
