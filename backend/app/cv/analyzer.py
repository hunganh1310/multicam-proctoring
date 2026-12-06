"""Điều phối các module CV trên các khung hình đã đồng bộ và suy ra đặc trưng hành vi.

Để giảm tải CPU, mỗi module chạy theo tần suất riêng (`*_every` trong cấu hình): kết quả
của lần chạy gần nhất được tái sử dụng cho các vòng ở giữa nếu còn "tươi" (< max_age giây).
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..streaming.sync import MAIN, SIDE, SyncedSet
from .types import CameraObservation, Hand, expand, overlap_ratio

log = logging.getLogger(__name__)


@dataclass
class Schedule:
    face_every: int = 1
    headpose_every: int = 1
    hands_every: int = 1
    yolo_every: int = 3
    max_age: float = 1.5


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
        desk_line: float = 0.62,
    ) -> dict[str, CameraObservation]:
        sch = self.schedule
        t_start = time.perf_counter()
        out: dict[str, CameraObservation] = {}
        for cam in cameras:
            frame = synced.get(cam)
            if frame is None:
                out[cam] = CameraObservation(cam, synced.ts, available=False)
                continue
            img = frame.image
            h, w = img.shape[:2]
            obs = CameraObservation(cam, frame.ts, True, w, h)
            p = prev.get(cam)
            reuse_ok = p is not None and p.available and (frame.ts - p.ts) <= sch.max_age
            if reuse_ok:
                obs.last_run = dict(p.last_run)

            def due(every: int, name: str) -> bool:
                """Chạy nếu chưa có kết quả dùng lại được, hoặc đã qua đủ `every` vòng kể từ lần chạy trước."""
                last = obs.last_run.get(name)
                return not reuse_ok or last is None or tick - last >= max(1, every)

            def ran(name: str) -> None:
                obs.fresh.add(name)
                obs.last_run[name] = tick

            if self.face and due(sch.face_every, "face"):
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
            if self.hands and due(sch.hands_every, "hands"):
                obs.hands = self._timed("hands_mediapipe", self.hands.detect, img)
                ran("hands")
            elif p:
                obs.hands = p.hands
            if self.objects and due(sch.yolo_every, "yolo"):
                obs.objects = self._timed("yolo", self.objects.detect, img)
                ran("yolo")
            elif p:
                obs.objects = p.objects
            if cam == MAIN and verify_ref is not None and self.face and obs.faces:
                emb = self._timed("face_sface", self.face.embed, img, obs.faces[0])
                obs.identity_sim = self.face.similarity(emb, verify_ref)
            derive_features(obs, desk_line=desk_line)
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


def _hand_near_points(hand: Hand, pts: list[tuple[float, float]], radius: float) -> bool:
    cand = np.vstack([hand.fingertips, hand.points[[0, 9]]])
    for px, py in pts:
        d = np.hypot(cand[:, 0] - px, cand[:, 1] - py)
        if float(d.min()) < radius:
            return True
    return False


def derive_features(obs: CameraObservation, desk_line: float = 0.62) -> None:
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

    # --- tay gần tai/miệng ---
    near_face = False
    if obs.hands:
        if obs.pose is not None and obs.pose.face_width > 0:
            pts = [obs.pose.ear_l, obs.pose.ear_r, obs.pose.mouth]
            r = 0.45 * obs.pose.face_width
            near_face = any(_hand_near_points(hd, pts, r) for hd in obs.hands)
        else:
            heads = [expand(fb.bbox, 0.35) for fb in faces]
            if not heads:  # ước lượng vùng đầu = 22% phía trên của khung người
                heads = [(p.bbox[0], p.bbox[1], p.bbox[2], p.bbox[1] + 0.22 * (p.bbox[3] - p.bbox[1])) for p in persons]
            for hd in obs.hands:
                hb = hd.bbox
                if any(overlap_ratio(head, hb) > 0.3 for head in heads):
                    near_face = True
    f["hand_near_face"] = near_face

    # --- cầm vật thể trong tay ---
    holding = False
    for hd in obs.hands:
        hb = expand(hd.bbox, 0.25)
        for o in phones + books + [o for o in obs.objects if o.cls == "phone" and o.conf >= 0.25]:
            if overlap_ratio(hb, o.bbox) > 0.25:
                holding = True
    f["holding_object"] = holding

    # --- tay dưới gầm bàn / ngoài vùng bàn (có ý nghĩa với camera phụ) ---
    if obs.camera == SIDE:
        y_desk = desk_line * h
        below = [hd for hd in obs.hands if hd.wrist[1] > y_desk]
        on_desk = [hd for hd in obs.hands if hd.wrist[1] <= y_desk]
        f["hands_below_desk"] = len(below) > 0
        f["hands_on_desk"] = len(on_desk)
        # Không thấy tay nào trong khi có người -> tay ở ngoài vùng quan sát của bàn
        f["hands_off_desk"] = bool(below) or (bool(persons or faces) and not obs.hands)
    else:
        f["hands_below_desk"] = None
        f["hands_on_desk"] = None
        # Camera chính: chỉ kết luận khi thấy cổ tay sát mép dưới khung hình
        f["hands_off_desk"] = True if any(hd.wrist[1] > 0.97 * h for hd in obs.hands) else None
    f["image_diag"] = math.hypot(w, h)
