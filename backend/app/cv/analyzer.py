"""Điều phối các module CV trên các khung hình đã đồng bộ và suy ra đặc trưng hành vi.

Để giảm tải CPU, mỗi module chạy theo tần suất riêng (`*_every` trong cấu hình): kết quả
của lần chạy gần nhất được tái sử dụng cho các vòng ở giữa nếu còn "tươi" (< max_age giây).
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from ..streaming.sync import MAIN, SIDE, SyncedSet
from .types import CameraObservation, expand, overlap_ratio

log = logging.getLogger(__name__)


@dataclass
class Schedule:
    face_every: int = 1
    headpose_every: int = 1
    hands_every: int = 1
    yolo_every: int = 3
    face_side_every: int = 2     # camera phụ chỉ cần biết có mấy khuôn mặt, không cần từng khung
    max_age: float = 1.5


# Tỉ lệ thời gian bận của vòng xử lý (thời gian xử lý / chu kỳ): vượt mức trên thì giãn lịch, dưới mức dưới thì trả lại
LOAD_HIGH, LOAD_LOW = 0.95, 0.6
LOAD_HOLD_S = 5.0
LOAD_ALPHA = 0.1


class LoadGovernor:
    """Giãn lịch các module phụ (YOLO, tay, mặt ở camera phụ) gấp đôi khi server không kịp xử lý, để hướng nhìn và
    khuôn mặt ở webcam vẫn được xem đủ dày. Dùng chung cho mọi lượt thi vì chung CPU và chung mô hình."""

    def __init__(self) -> None:
        self.stride = 1
        self.load = 0.0
        self._changed = float("-inf")

    def report(self, busy_ratio: float, now: float) -> None:
        self.load += LOAD_ALPHA * (min(busy_ratio, 3.0) - self.load)
        want = 2 if self.load > LOAD_HIGH else 1 if self.load < LOAD_LOW else self.stride
        if want != self.stride and now - self._changed >= LOAD_HOLD_S:
            self.stride, self._changed = want, now
            log.info("Tải xử lý %.0f%% -> %s", self.load * 100, "giãn lịch nhận diện" if want > 1 else "lịch bình thường")


@dataclass
class ModuleTimings:
    """Thời gian xử lý (ms) của từng module, phục vụ đo hiệu năng."""

    samples: dict[str, list[float]] = field(default_factory=dict)

    def add(self, name: str, ms: float) -> None:
        lst = self.samples.setdefault(name, [])
        lst.append(ms)
        if len(lst) > 2000:
            del lst[:1000]

    def summary(self) -> dict[str, dict[str, float]]:
        out = {}
        for k, v in self.samples.items():
            if v:
                a = np.asarray(v)
                out[k] = {"mean": float(a.mean()), "p95": float(np.percentile(a, 95)), "n": len(v)}
        return out


class Analyzer:
    def __init__(self, face=None, headpose=None, hands=None, objects=None, schedule: Schedule | None = None) -> None:
        self.face = face
        self.headpose = headpose
        self.hands = hands
        self.objects = objects
        self.schedule = schedule or Schedule()
        self.timings = ModuleTimings()
        self.governor = LoadGovernor()

    @classmethod
    def load(cls, models_dir: Path, yolo_model: str, yolo_conf: float, device: str, schedule: Schedule,
             blendshapes: bool | None = None) -> Analyzer:
        from .face import FaceAnalyzer
        from .landmarks import HandDetector, HeadPoseEstimator
        from .objects import ObjectDetector

        if blendshapes is None:
            from ..config import get_settings
            blendshapes = get_settings().face_blendshapes
        yolo_path = models_dir / yolo_model
        an = cls(
            FaceAnalyzer(models_dir),
            HeadPoseEstimator(models_dir, blendshapes=blendshapes),
            HandDetector(models_dir),
            ObjectDetector(yolo_path if yolo_path.exists() else yolo_model, yolo_conf, device),
            schedule,
        )
        an.warmup()
        return an

    def warmup(self) -> None:
        """Chạy thử một lần để khởi tạo runtime (lần suy luận đầu của YOLO rất chậm)."""
        dummy = np.zeros((480, 640, 3), np.uint8)
        for m in (self.face and self.face.detect, self.headpose and self.headpose.estimate,
                  self.hands and self.hands.detect, self.objects and self.objects.detect):
            if m:
                m(dummy)

    def _timed(self, name: str, fn, *args):
        t0 = time.perf_counter()
        r = fn(*args)
        self.timings.add(name, (time.perf_counter() - t0) * 1000)
        return r

    # ------------------------------------------------------------------
    def analyze(
        self,
        synced: SyncedSet,
        tick: int,
        prev: dict[str, CameraObservation],
        *,
        cameras: tuple[str, ...] = (MAIN, SIDE),
        verify_ref: np.ndarray | None = None,
    ) -> dict[str, CameraObservation]:
        sch = self.schedule
        slow = self.governor.stride
        t_start = time.perf_counter()
        out: dict[str, CameraObservation] = {}
        for cam in cameras:
            frame = synced.get(cam)
            if frame is None:
                out[cam] = CameraObservation(cam, synced.ts, available=False)
                continue
            p = prev.get(cam)
            reuse_ok = p is not None and p.available and (frame.ts - p.ts) <= sch.max_age
            if reuse_ok and p.ts == frame.ts:  # đúng khung đã phân tích ở vòng trước
                out[cam] = replace(p, fresh=set())
                continue
            try:
                img = frame.image
            except ValueError:  # ảnh hỏng: camera này không cho biết gì, camera kia vẫn phải được phân tích
                out[cam] = CameraObservation(cam, synced.ts, available=False)
                continue
            h, w = img.shape[:2]
            obs = CameraObservation(cam, frame.ts, True, w, h)
            if reuse_ok:
                obs.last_run, obs.run_ts = dict(p.last_run), dict(p.run_ts)

            def due(every: int, name: str) -> bool:
                """Chạy nếu chưa có kết quả dùng lại được, kết quả đã cũ hơn `max_age` (vòng xử lý chậm), hoặc đã qua đủ
                `every` vòng kể từ lần chạy trước."""
                last = obs.last_run.get(name)
                return (not reuse_ok or last is None or tick - last >= max(1, every)
                        or frame.ts - obs.run_ts[name] > sch.max_age)

            def ran(name: str) -> None:
                obs.fresh.add(name)
                obs.last_run[name], obs.run_ts[name] = tick, frame.ts

            if self.face and due(sch.face_every if cam == MAIN else sch.face_side_every * slow, "face"):
                obs.faces = self._timed("face_yunet", self.face.detect, img)
                ran("face")
            elif p:
                obs.faces = p.faces
            if cam == MAIN and self.headpose and due(sch.headpose_every, "pose"):
                poses = self._timed("headpose_mediapipe", self.headpose.estimate, img)
                obs.pose = poses[0] if poses else None
                ran("pose")
            elif p:
                obs.pose = p.pose
            if cam == MAIN:
                _update_mouth_hist(obs, p if reuse_ok else None)
            # Tay chỉ dùng làm bằng chứng ở camera phụ (xem rules._side_hands) -> không chạy trên webcam
            if cam == SIDE and self.hands and due(sch.hands_every * slow, "hands"):
                obs.hands = self._timed("hands_mediapipe", self.hands.detect, img)
                ran("hands")
            elif p:
                obs.hands = p.hands
            if self.objects and due(sch.yolo_every * slow, "yolo"):
                obs.objects = self._timed("yolo", self.objects.detect, img)
                ran("yolo")
            elif p:
                obs.objects = p.objects
            if cam == MAIN and verify_ref is not None and self.face and obs.faces:
                emb = self._timed("face_sface", self.face.embed, img, obs.faces[0])
                obs.identity_sim = self.face.similarity(emb, verify_ref)
            derive_features(obs)
            if "hands" not in obs.last_run:  # không chạy nhận diện tay -> không biết, không phải "không có tay"
                obs.feats["n_hands"] = obs.feats["holding_object"] = None
            out[cam] = obs
        self.timings.add("pipeline_total", (time.perf_counter() - t_start) * 1000)
        return out


# ----------------------------------------------------------------------
# Suy diễn đặc trưng hành vi từ kết quả thô
# ----------------------------------------------------------------------
PHONE_CONF = 0.40
BOOK_CONF = 0.45
# Hướng nhìn tổng hợp = góc đầu + góc mắt: gaze = ±1 tương ứng mắt xoay khoảng bao nhiêu độ
GAZE_YAW_DEG = 25.0
GAZE_PITCH_DEG = 20.0
GAZE_DOWN = -0.4          # gaze_y <= ngưỡng -> mắt nhìn xuống rõ (chưa trừ tư thế chuẩn)
# Miệng: jawOpen biến thiên (max - min) trong ~1 s vượt ngưỡng -> đang mấp máy/nói
MOUTH_WINDOW_S = 1.0
MOUTH_MOVING_RANGE = 0.10
MOUTH_MIN_SAMPLES = 3


def _update_mouth_hist(obs: CameraObservation, prev: CameraObservation | None) -> None:
    """Giữ chuỗi (ts, jawOpen) trong MOUTH_WINDOW_S giây gần nhất (chỉ thêm khi Face Landmarker vừa chạy)."""
    hist = list(prev.mouth_hist) if prev is not None else []
    if "pose" in obs.fresh:
        if obs.pose is not None and obs.pose.jaw_open is not None:
            hist.append((obs.ts, float(obs.pose.jaw_open)))
        else:
            hist = []  # mất mặt -> chuỗi bị ngắt
    obs.mouth_hist = [(t, v) for t, v in hist if obs.ts - t <= MOUTH_WINDOW_S + 1e-6]


def derive_features(obs: CameraObservation) -> None:
    f = obs.feats
    w, h = obs.width or 1, obs.height or 1
    faces = [fb for fb in obs.faces if fb.score >= 0.75]
    persons = [o for o in obs.objects if o.cls == "person" and o.conf >= 0.45]
    phones = [o for o in obs.objects if o.cls == "phone" and o.conf >= PHONE_CONF]
    books = [o for o in obs.objects if o.cls == "book" and o.conf >= BOOK_CONF]

    f["n_faces"] = len(faces)
    f["n_persons"] = len(persons)
    f["n_people"] = max(len(faces), len(persons))
    f["person_present"] = bool(faces or persons)
    f["face_present"] = bool(faces)
    f["phone"] = max((o.conf for o in phones), default=0.0)
    f["book"] = max((o.conf for o in books), default=0.0)
    f["n_hands"] = len(obs.hands)

    # --- tư thế đầu + hướng nhìn của mắt (chỉ camera chính) ---
    pose = obs.pose
    if pose is not None:
        f["yaw"], f["pitch"], f["roll"] = pose.yaw, pose.pitch, pose.roll
        f["gaze_x"], f["gaze_y"], f["eyes_closed"] = pose.gaze_x, pose.gaze_y, pose.eyes_closed
        f["gaze_down"] = None if pose.gaze_y is None else pose.gaze_y <= GAZE_DOWN
        # Hướng nhìn tổng hợp (độ): mắt không ước lượng được -> chỉ dùng góc đầu
        f["yaw_eff"] = pose.yaw + GAZE_YAW_DEG * (pose.gaze_x or 0.0)
        f["pitch_eff"] = pose.pitch + GAZE_PITCH_DEG * (pose.gaze_y or 0.0)
        f["mouth_open"] = pose.jaw_open
    else:
        for k in ("yaw", "pitch", "roll", "gaze_x", "gaze_y", "eyes_closed", "gaze_down", "yaw_eff", "pitch_eff", "mouth_open"):
            f[k] = None
    # --- miệng mấp máy (camera chính, cần lịch sử jawOpen ~1 s) ---
    if pose is not None and pose.jaw_open is not None and len(obs.mouth_hist) >= MOUTH_MIN_SAMPLES:
        vals = [v for _, v in obs.mouth_hist]
        f["mouth_moving"] = (max(vals) - min(vals)) >= MOUTH_MOVING_RANGE
    else:
        f["mouth_moving"] = None

    # --- cầm vật thể trong tay (bằng chứng phụ cho LOOK_DOWN/LOOK_AWAY, không cảnh báo riêng) ---
    holding = False
    for hd in obs.hands:
        hb = expand(hd.bbox, 0.25)
        for o in phones + books + [o for o in obs.objects if o.cls == "phone" and o.conf >= 0.25]:
            if overlap_ratio(hb, o.bbox) > 0.25:
                holding = True
    f["holding_object"] = holding

    f["image_diag"] = math.hypot(w, h)
