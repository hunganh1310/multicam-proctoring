"""Bộ xử lý cho một lượt thi: nhận khung hình, đồng bộ, chạy pipeline CV và risk engine."""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import replace

import numpy as np

from ..audio.analysis import VoiceDetector
from ..audio.buffer import AudioChunk, AudioRingBuffer
from ..audio.monitor import AUDIO_EVENT_TYPES, AudioAction, AudioMonitor, AudioProfile
from ..config import Settings
from ..cv.analyzer import Analyzer
from ..cv.types import CameraObservation
from ..evidence.recorder import EvidenceRecorder, RawRecorder
from ..risk.engine import Alert, RiskEngine
from ..risk.rules import label_of
from .devices import MIC, DeviceWatch
from .frames import Frame, RingBuffer
from .pause import PauseState
from .sync import CAMERAS, MAIN, SIDE, FrameSynchronizer

log = logging.getLogger(__name__)

# Gói âm thanh chờ CV xử lý tới cùng mốc thời gian (để lấy `mouth_moving` tương ứng) tối đa mức chờ ghép hai camera
# (`sync_max_wait_s`) cộng thêm bấy nhiêu giây. CV theo kịp thì không phải chờ.
AUDIO_HOLD_MARGIN_S = 1.0
MOUTH_MATCH_S = 0.6     # dung sai ghép gói âm thanh với quan sát camera chính
AUDIO_RECEIVING_S = 3.0
# Hình tới trễ hơn, hoặc nhận được ít khung hơn tỉ lệ này so với capture_hz -> báo giám thị "mạng yếu"
NET_WEAK_DELAY_S = 1.0
NET_WEAK_FPS_RATIO = 0.6
# Camera chập chờn: các lần ngắt đều ngắn hơn ngưỡng CAMERA_LOST nhưng cộng lại quá nhiều thì vẫn ghi CAMERA_LOST
BLIND_GAP_S = 1.2       # im lặng quá mức này mới tính là không nhìn thấy
BLIND_WINDOW_S = 60.0
BLIND_LIMIT_S = 30.0
BLIND_REPEAT_S = 300.0  # mỗi camera báo chập chờn không dày hơn mức này
MIN_FRAME_STEP_S = 0.05 # giờ chụp phải tiến ít nhất bấy nhiêu thì khung mới được tính là hình mới
UNPAIRED_LIMIT_S = 10.0 # camera vẫn gửi nhưng hình tới quá trễ, không ghép và phân tích được suốt bấy lâu -> CAMERA_LOST


class AttemptProcessor:
    def __init__(
        self,
        attempt_id: int,
        settings: Settings,
        analyzer: Analyzer | None,
        *,
        ref_embedding: np.ndarray | None = None,
        record_raw: bool = False,
        emit: Callable[[dict], None] | None = None,
        persist_alert: Callable[[Alert, str | None], int | None] | None = None,
        persist_update: Callable[[Alert], None] | None = None,
        audio_profile: dict | None = None,
        pause: PauseState | None = None,
        require_side: bool = False,
        persist_pause: Callable[[PauseState], None] | None = None,
        notify_candidate: Callable[[dict], None] | None = None,
    ) -> None:
        self.attempt_id = attempt_id
        self.s = settings
        self.analyzer = analyzer
        self.ref_embedding = ref_embedding
        self.emit = emit or (lambda m: None)
        self.persist_alert = persist_alert
        self.persist_update = persist_update
        self.buffers = {c: RingBuffer(settings.ring_seconds) for c in CAMERAS}
        self.sync = FrameSynchronizer(self.buffers, settings.sync_tolerance_s, wait_s=settings.sync_wait_s,
                                      max_wait_s=settings.sync_max_wait_s, stale_s=settings.stale_ms / 1000.0)
        self.engine = RiskEngine(
            on_alert=self._on_alert, on_end=self._on_end, verify_threshold=settings.verify_threshold
        )
        self.evidence = EvidenceRecorder(
            settings.evidence_dir, attempt_id, settings.clip_before_s, settings.clip_after_s, settings.clip_fps
        )
        self.raw = RawRecorder(settings.recordings_dir, attempt_id) if record_raw else None
        self.connected: dict[str, bool] = {c: False for c in CAMERAS}
        self.side_source: str | None = None  # "phone" (QR) | "usb" (webcam cắm vào máy tính)
        # Thống kê do client tự báo qua {"type":"stats_client"} (bậc chất lượng, mốc bị bỏ, kbps)
        self.client_stats: dict[str, dict] = {}
        self._lost_flag: dict[str, bool] = {c: False for c in CAMERAS}
        self._blind: dict[str, deque[tuple[float, float]]] = {c: deque() for c in CAMERAS}  # (lúc xét, số giây mất hình)
        self._blind_reported: dict[str, float] = {}
        self._unpaired: dict[str, float] = {}            # camera còn gửi mà không được phân tích -> từ lúc nào
        self._newest_ts: dict[str, float] = {}           # giờ chụp mới nhất đã được tính là có tín hiệu
        self._bad_image: set[str] = set()                # camera mà ảnh gần nhất không giải mã được
        self._last_check = time.time()
        self._cur_frames: dict[str, Frame | None] = {}   # bộ khung đang phân tích
        self._active = False           # chỉ phân tích khi đang làm bài
        self._active_since: float | None = None
        self._main_connected_at: float | None = None
        # --- âm thanh (gói AUD1 trên WS camera chính) ---
        self.audio = AudioRingBuffer(settings.ring_seconds)
        self._audio_pending: deque[AudioChunk] = deque()
        self.vad = VoiceDetector()     # chỉ dùng trong luồng xử lý
        self.last_audio: AudioChunk | None = None
        self._main_hist: deque[tuple[float, bool | None, bool | None]] = deque(maxlen=60)
        # Giữ khoá này khi chạy luật âm thanh và mỗi khi ĐỔI `self.pause` (luồng xử lý, luồng request)
        self._audio_lock = threading.RLock()
        self.pause = pause or PauseState()
        self.monitor = AudioMonitor(AudioProfile.from_json(audio_profile), self.pause)
        self.devices = DeviceWatch(require_side, settings.device_lost_pause_s, settings.stale_ms / 1000.0, time.time(),
                                   settings.network_lost_pause_s)
        self.persist_pause = persist_pause
        self.notify_candidate = notify_candidate or (lambda m: None)
        self.tick = 0
        self.last_obs: dict[str, CameraObservation] = {}
        # Quan sát gần nhất CÓ HÌNH của mỗi camera: thiếu một vòng thì vòng sau vẫn dùng lại được kết quả cũ còn tươi
        self._prev_obs: dict[str, CameraObservation] = {}
        self.last_latency_ms = 0.0
        self._last_verify = 0.0
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._last_status_emit = 0.0

    # ------------------------------------------------------------------
    @property
    def active(self) -> bool:
        return self._active

    @active.setter
    def active(self, v: bool) -> None:
        if v and not self._active:
            self._active_since = time.time()
        self._active = bool(v)

    def push_audio(self, c: AudioChunk) -> None:
        """Gọi từ event loop (WS): chỉ đưa vào buffer + hàng đợi, phân tích ở luồng xử lý."""
        self.audio.push(c)
        self.devices.seen(MIC, c.recv_ts)
        self._audio_pending.append(c)

    def set_audio_profile(self, profile: AudioProfile) -> None:
        with self._audio_lock:
            self.monitor.profile = profile

    def push_frame(self, f: Frame) -> None:
        self.buffers[f.camera].push(f)
        # Gói vẫn tới mà không giám sát được gì (ảnh hỏng, giờ chụp đứng yên) thì coi như camera đã mất: nếu không,
        # gửi rác là tắt được nhận diện mà không sinh cảnh báo nào
        if f.camera not in self._bad_image and f.ts - self._newest_ts.get(f.camera, float("-inf")) >= MIN_FRAME_STEP_S:
            self._newest_ts[f.camera] = f.ts
            self.devices.seen(f.camera, f.recv_ts)
        if self.raw is not None and self.active:
            self.raw.write(f)

    def set_client_stats(self, cam: str, msg: dict) -> None:
        """Lưu thống kê client gửi lên (đã lọc trường, chỉ nhận số/chuỗi ngắn)."""
        out: dict = {"ts": time.time()}
        for k in ("tier", "dropped", "kbps", "width", "quality", "hz"):
            v = msg.get(k)
            if isinstance(v, bool):
                continue
            if isinstance(v, (int, float)):
                out[k] = round(float(v), 2) if isinstance(v, float) else v
            elif isinstance(v, str) and len(v) <= 32:
                out[k] = v
        self.client_stats[cam] = out

    def set_connected(self, cam: str, ok: bool, clean: bool = False) -> None:
        """`clean`: phía thí sinh chủ động đóng kết nối (rời trang, rút camera), không phải rớt mạng."""
        self.connected[cam] = ok
        if ok:
            if cam == MAIN:
                self._main_connected_at = time.time()
        else:
            self.devices.dropped(cam, time.time(), clean)
        self.emit({"type": "camera", "attempt_id": self.attempt_id, "camera": cam, "connected": ok})

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name=f"attempt-{self.attempt_id}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        # Chờ luật âm thanh đang chạy dở xong: sau stop() không còn ghi trạng thái tạm dừng vào CSDL nữa
        with self._audio_lock:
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
            try:
                self.process_audio(time.time())
            except Exception:
                log.exception("xử lý âm thanh lỗi (attempt %s)", self.attempt_id)
            try:
                self.check_devices(time.time())
            except Exception:
                log.exception("kiểm tra thiết bị lỗi (attempt %s)", self.attempt_id)
            dt = time.perf_counter() - t0
            if self.active and self.analyzer is not None:
                self.analyzer.governor.report(dt / period, time.time())
            self._stop.wait(max(0.005, period - dt))

    def step(self, now: float, synced=None) -> dict[str, CameraObservation] | None:
        """Một vòng xử lý. `synced` được truyền vào khi phát lại offline."""
        self._check_lost(now)
        if synced is None:
            synced = self.sync.latest(now)
        if synced is None:
            self._check_unpaired(now, None)
            self._emit_status(now)
            return None
        for c, f in self._cur_frames.items():
            if f is not None and f is not synced.frames.get(c):
                f.release()
        self._cur_frames = synced.frames
        self._check_unpaired(now, synced)
        verify_ref = None
        if self.ref_embedding is not None and now - self._last_verify >= self.s.verify_interval_s:
            verify_ref = self.ref_embedding
        obs = (
            self.analyzer.analyze(synced, self.tick, self._prev_obs, verify_ref=verify_ref)
            if self.analyzer
            else {}
        )
        self.tick += 1
        for c, o in obs.items():
            if synced.get(c) is not None:
                (self._bad_image.discard if o.available else self._bad_image.add)(c)
        if self._stop.is_set():  # bài thi kết thúc trong lúc đang phân tích -> bỏ kết quả
            return None
        if verify_ref is not None:
            sim = obs.get(MAIN).identity_sim if obs.get(MAIN) else None
            if sim is not None:
                self._last_verify = now
                self.emit({"type": "verify", "attempt_id": self.attempt_id, "similarity": round(sim, 3)})
                self.engine.verification(synced.ts, sim)
        self.engine.update(synced.ts, obs)
        m = obs.get(MAIN)
        if m is not None and m.available:
            self._main_hist.append((synced.ts, m.feats.get("face_present"), m.feats.get("mouth_moving")))
        else:
            self._main_hist.append((synced.ts, None, None))
        self.last_obs = obs
        self._prev_obs.update({c: o for c, o in obs.items() if o.available})
        self.last_latency_ms = (time.time() - synced.ts) * 1000.0 if synced.ts > 1e9 else 0.0
        self._emit_status(now)
        return obs

    def _check_lost(self, now: float) -> None:
        """CAMERA_LOST khi camera đã từng có hình mà ngừng quá `camera_lost_event_s` (chập chờn ngắn hơn thì bỏ qua)."""
        for cam in CAMERAS:
            last = self.devices.last_seen(cam)
            if last is None:
                continue
            silent = now - max(last, self._active_since or 0.0)
            blind = self._blind[cam]
            while blind and now - blind[0][0] > BLIND_WINDOW_S:
                blind.popleft()
            if silent <= self.s.camera_lost_event_s:
                self._lost_flag[cam] = False
                if silent > BLIND_GAP_S:
                    blind.append((now, min(silent, now - self._last_check)))
                    total = sum(dt for _, dt in blind)
                    if total > BLIND_LIMIT_S and now - self._blind_reported.get(cam, 0.0) > BLIND_REPEAT_S:
                        blind.clear()
                        self._blind_reported[cam] = now
                        self.engine.instant("CAMERA_LOST", now, {
                            "camera": cam, "since": now - BLIND_WINDOW_S, "reason": "unstable",
                            "blind_s": round(total, 1)}, cameras=[cam])
            elif not self._lost_flag[cam]:
                self._lost_flag[cam] = True
                blind.clear()
                reason = "disconnect" if not self.connected[cam] else "bad_image" if cam in self._bad_image else "no_frames"
                self.engine.instant("CAMERA_LOST", now, {"camera": cam, "since": last, "reason": reason}, cameras=[cam])
        self._last_check = now

    def _check_unpaired(self, now: float, synced) -> None:
        """CAMERA_LOST khi camera vẫn gửi nhưng hình không hề được phân tích (trễ quá giới hạn chờ ghép; `synced` = None:
        vòng này không có bộ khung nào)."""
        for cam in CAMERAS:
            if (synced is not None and synced.get(cam) is not None) or not self.devices.has_signal(cam, now):
                self._unpaired.pop(cam, None)
            elif now - self._unpaired.setdefault(cam, now) > UNPAIRED_LIMIT_S:
                since, self._unpaired[cam] = self._unpaired[cam], float("inf")  # một lần mỗi đợt
                self.engine.instant("CAMERA_LOST", now, {"camera": cam, "since": since, "reason": "too_late"},
                                    cameras=[cam])

    # ------------------------------------------------------------------ âm thanh
    def _mouth_at(self, t: float) -> tuple[bool | None, bool | None]:
        """(face_present, mouth_moving) của camera chính gần thời điểm t nhất; không có -> (None, None)."""
        best, best_d = (None, None), MOUTH_MATCH_S
        for ts, face, mouth in reversed(self._main_hist):
            d = abs(ts - t)
            if d <= best_d:
                best, best_d = (face, mouth), d
            elif ts < t - MOUTH_MATCH_S:
                break
        return best

    def process_audio(self, now: float) -> None:
        """Phân tích các gói âm thanh đang chờ (dBFS + VAD) và chạy luật âm thanh khi đang thi."""
        last_obs_ts = self._main_hist[-1][0] if self._main_hist else None
        while self._audio_pending:
            c = self._audio_pending[0]
            # Webcam còn hình thì chờ CV xử lý tới cùng mốc để có mouth_moving tương ứng
            if (self.active and self.analyzer is not None and last_obs_ts is not None and self.devices.has_signal(MAIN, now)
                    and c.end_ts > last_obs_ts + 0.3 and now - c.recv_ts < self.s.sync_max_wait_s + AUDIO_HOLD_MARGIN_S):
                break
            self._audio_pending.popleft()
            c.db, c.speech, c.vad_ratio = self.vad.analyze(c.pcm, c.rate, self.monitor.profile.noise_db)
            self.last_audio = c
            if not self.active:
                continue
            face, mouth = self._mouth_at(c.ts + c.duration / 2)
            c.extra = {"face_present": face, "mouth_moving": mouth}
            with self._audio_lock:
                acts = self.monitor.update(c.ts, c.duration, c.db, c.speech, face, mouth)
                self._apply_audio(acts)
        # Chỉ xét khi webcam (chung kết nối với micro) còn hình: rớt mạng không phải là mất micro
        if self.active and self.connected[MAIN] and self.devices.has_signal(MAIN, now):
            since = max(self._active_since or now, self._main_connected_at or 0.0, self.devices.main_since)
            with self._audio_lock:
                self._apply_audio(self.monitor.check_mic(now, self.audio.last_recv, since))

    def _apply_audio(self, acts: list[AudioAction]) -> None:
        if self._stop.is_set():
            return
        for act in acts:
            if act.kind == "event":
                self.engine.instant(act.type, act.ts, {**act.details, "since": act.start_ts}, cameras=["mic"])
            elif act.kind == "pause":
                if self.pause.add(act.type, time.time()):
                    self._publish_pause()
            elif act.kind == "resume":
                if self.pause.clear(time.time()):
                    self._publish_pause(by=act.type)

    def check_devices(self, now: float) -> None:
        """Tự tạm dừng khi webcam chính / camera phụ bắt buộc / micro mất tín hiệu quá `device_lost_pause_s`."""
        with self._audio_lock:
            if not self.active or self._stop.is_set():
                return
            # list: phải thêm hết mọi lý do rồi mới phát một thông điệp
            if any([self.pause.add(r, now) for r in self.devices.lost(now, self._active_since or 0.0)]):
                self._publish_pause()

    def proctor_pause(self) -> bool:
        """Giám thị tạm dừng (gọi từ luồng request). False nếu đang dừng thủ công sẵn."""
        with self._audio_lock:
            if self._stop.is_set() or not self.pause.proctor_pause(time.time()):
                return False
            self._publish_pause()
            return True

    def proctor_resume(self) -> bool:
        """Giám thị cho tiếp tục (gọi từ luồng request). False nếu không đang dừng.

        Thiết bị nào đang mất thì không dừng lại vì đúng lần mất đó nữa."""
        with self._audio_lock:
            now = time.time()
            if self._stop.is_set() or not self.pause.clear(now):
                return False
            self.devices.ignore_current_loss(now)
            self._publish_pause(by="proctor")
            return True

    def _publish_pause(self, by: str = "") -> None:
        """Lưu trạng thái dừng vừa đổi rồi báo thí sinh và giám thị (đang giữ `_audio_lock`)."""
        if self.persist_pause:
            try:
                self.persist_pause(replace(self.pause))
            except Exception:
                log.exception("lưu trạng thái tạm dừng thất bại")
        msg = self.pause.message(by)
        self.notify_candidate(msg)
        self.emit({**msg, "attempt_id": self.attempt_id, "paused_total_s": round(self.pause.total_s, 1)})
        log.info("Lượt thi %s: %s (%s, lần %d)", self.attempt_id, "TẠM DỪNG" if self.pause.paused else "TIẾP TỤC",
                 by or ", ".join(self.pause.reasons), self.pause.count)

    def audio_status(self) -> dict:
        c = self.last_audio
        p = self.monitor.profile
        last = self.audio.last_recv
        return {
            "db": round(c.db, 1) if c is not None and c.db is not None else None,
            "speech": c.speech if c is not None else None,
            "vad_ratio": c.vad_ratio if c is not None else None,
            **p.to_dict(),
            "receiving": last is not None and time.time() - last < AUDIO_RECEIVING_S,
            "kbps": self.audio.kbps() if last is not None and time.time() - last < AUDIO_RECEIVING_S else 0.0,
            "vad": self.vad.backend,
        }

    # ------------------------------------------------------------------
    def _on_alert(self, a: Alert) -> None:
        if self._stop.is_set():  # bài thi đã kết thúc: không ghi thêm cảnh báo
            return
        name = f"ev_{int(a.alert_ts * 1000)}_{a.type.lower()}"
        # Cảnh báo theo luật: đúng bộ khung vừa phân tích (camera chậm có thể được ghép với khung lệch mốc)
        frames = self._cur_frames if a.tier != "instant" else {c: self.buffers[c].latest() for c in CAMERAS}
        is_audio = a.type in AUDIO_EVENT_TYPES
        note = ""
        if is_audio:
            d = a.details
            note = f"MIC {a.type}"
            if d.get("db") is not None:
                note += f"  {d['db']:+.0f} dBFS"
            if d.get("threshold_db") is not None:
                note += f" (thr {d['threshold_db']:+.0f})"
            if d.get("duration_s") is not None:
                note += f"  {d['duration_s']:.1f}s"
        snap = None
        try:
            if any(frames.values()):
                snap = self.evidence.snapshot(name, frames, self.last_obs, note)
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
        if a.tier != "instant" or a.type == "IDENTITY_MISMATCH" or is_audio:
            def done(rel: str | None, wav: str | None = None, a=a):
                if self.persist_update and (rel or wav):
                    if rel:
                        a.details["clip"] = rel
                    if wav:
                        a.details["audio"] = wav
                    self.persist_update(a)
                self.emit({"type": "evidence", "attempt_id": self.attempt_id, "event_id": a.db_id, "clip": rel,
                           "audio": wav})
            # Sự kiện âm thanh: cửa sổ [−5 s, +3 s] quanh thời điểm phát; sự kiện hình ảnh cũng kèm WAV cùng khoảng
            self.evidence.schedule_clip(name, self.buffers, a.alert_ts, a.alert_ts if is_audio else a.start_ts, done,
                                        audio=self.audio)

    def _on_end(self, a: Alert) -> None:
        if a.db_id is None and self._stop.is_set():  # cảnh báo đã bị bỏ ở _on_alert
            return
        if self.persist_update:
            self.persist_update(a)
        self.emit({"type": "alert_end", "attempt_id": self.attempt_id, "event_id": a.db_id, "end_ts": a.end_ts})

    # ------------------------------------------------------------------
    def status(self) -> dict:
        feats = {c: {k: v for k, v in o.feats.items() if k != "image_diag"} for c, o in self.last_obs.items() if o.available}
        skew = self.sync.skew_stats()
        now = time.time()
        return {
            "attempt_id": self.attempt_id,
            "active": self.active,
            "connected": self.connected,
            "side_source": self.side_source,
            "fps": {c: round(b.fps(now), 1) for c, b in self.buffers.items()},
            "skew": skew,
            "sync": {
                "capture_hz": self.s.effective_capture_hz,
                "tolerance_ms": round(self.sync.tolerance * 1000.0, 1),
                # trung vị |ts_side - ts_main| của các cặp đã ghép (ms); None nếu chưa có cặp nào
                "median_skew_ms": skew.get(SIDE, {}).get("median_abs_ms"),
            },
            "kbps": {c: round(b.kbps(now), 1) for c, b in self.buffers.items()},
            "net": self.net_status(now),
            "client_stats": {c: v for c, v in self.client_stats.items() if now - v["ts"] < 30},
            "live": self.engine.live_status(),
            "risk": self.engine.risk_score(self.engine.alerts),
            "latency_ms": round(self.last_latency_ms, 1),
            "features": feats,
            "baseline": {"yaw": self.engine.ctx.base_yaw, "pitch": self.engine.ctx.base_pitch},
            **self.pause.info(),
            "paused_total_s": round(self.pause.total_at(now), 1),
            "devices": self.devices.signals(now),
            "audio": self.audio_status(),
        }

    def net_status(self, now: float) -> dict[str, dict | None]:
        """Chất lượng đường truyền mỗi camera cho giám thị: good | weak | lost; None nếu camera chưa từng nối."""
        out: dict[str, dict | None] = {}
        for c, b in self.buffers.items():
            if self.devices.last_seen(c) is None:
                out[c] = None
                continue
            delay = b.delay(now)
            if delay is None or not self.devices.has_signal(c, now):
                state = "lost"
            elif delay > NET_WEAK_DELAY_S or b.fps(now) < NET_WEAK_FPS_RATIO * self.s.effective_capture_hz:
                state = "weak"
            else:
                state = "good"
            out[c] = {"state": state, "delay_ms": None if delay is None else round(delay * 1000)}
        return out

    def _emit_status(self, now: float) -> None:
        if now - self._last_status_emit >= 1.0:
            self._last_status_emit = now
            self.emit({"type": "status", **self.status()})


__all__ = ["AttemptProcessor", "MAIN", "SIDE"]
