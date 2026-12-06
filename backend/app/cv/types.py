from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

BBox = tuple[float, float, float, float]  # x1, y1, x2, y2 (pixel)


@dataclass
class FaceBox:
    bbox: BBox
    score: float
    raw: np.ndarray  # hàng 15 giá trị của YuNet (bbox + 5 điểm mốc + score), dùng cho SFace


@dataclass
class HeadPose:
    yaw: float    # độ, dương = quay sang phải ảnh
    pitch: float  # độ, dương = ngẩng lên
    roll: float
    # Một số điểm mốc (pixel) phục vụ luật cử chỉ tay
    nose: tuple[float, float] = (0, 0)
    mouth: tuple[float, float] = (0, 0)
    ear_l: tuple[float, float] = (0, 0)
    ear_r: tuple[float, float] = (0, 0)
    face_width: float = 0.0
    # Hướng nhìn của mắt (cv/gaze.py); None khi không ước lượng được
    gaze_x: float | None = None   # [-1, 1], dương = mắt nhìn sang phải ảnh
    gaze_y: float | None = None   # [-1, 1], dương = mắt nhìn lên
    eyes_closed: bool | None = None
    blink: float | None = None    # eyeBlink trung bình (0..1)
    jaw_open: float | None = None  # blendshape jawOpen (0..1)


@dataclass
class Hand:
    handedness: str
    points: np.ndarray  # (21, 2) pixel
    score: float

    @property
    def bbox(self) -> BBox:
        x1, y1 = self.points.min(axis=0)
        x2, y2 = self.points.max(axis=0)
        return float(x1), float(y1), float(x2), float(y2)

    @property
    def wrist(self) -> tuple[float, float]:
        return float(self.points[0, 0]), float(self.points[0, 1])

    @property
    def fingertips(self) -> np.ndarray:
        return self.points[[4, 8, 12, 16, 20]]


@dataclass
class ObjDet:
    cls: str
    conf: float
    bbox: BBox


@dataclass
class CameraObservation:
    """Kết quả phân tích một khung hình của một camera tại thời điểm ts."""

    camera: str
    ts: float
    available: bool = True
    width: int = 0
    height: int = 0
    faces: list[FaceBox] = field(default_factory=list)
    pose: HeadPose | None = None
    hands: list[Hand] = field(default_factory=list)
    objects: list[ObjDet] = field(default_factory=list)
    identity_sim: float | None = None
    # Cờ cho biết module nào đã chạy trên khung này (còn lại là kết quả tái sử dụng)
    fresh: set[str] = field(default_factory=set)
    # Vòng (tick) chạy gần nhất của từng module, phục vụ lịch chạy theo tần suất
    last_run: dict[str, int] = field(default_factory=dict)
    # Các đặc trưng suy diễn (được điền bởi analyzer.derive_features)
    feats: dict[str, float | bool | int | None] = field(default_factory=dict)
    # Lịch sử ngắn (ts, jawOpen) của camera chính để suy ra `mouth_moving`
    mouth_hist: list[tuple[float, float]] = field(default_factory=list)

    def objs(self, cls: str) -> list[ObjDet]:
        return [o for o in self.objects if o.cls == cls]


def iou(a: BBox, b: BBox) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def overlap_ratio(a: BBox, b: BBox) -> float:
    """Tỷ lệ diện tích của b nằm trong a."""
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return inter / area_b if area_b > 0 else 0.0


def expand(b: BBox, ratio: float) -> BBox:
    w, h = b[2] - b[0], b[3] - b[1]
    return b[0] - w * ratio, b[1] - h * ratio, b[2] + w * ratio, b[3] + h * ratio
