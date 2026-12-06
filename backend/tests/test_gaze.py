"""Hướng nhìn mắt trên điểm mốc giả, đặc trưng hướng nhìn tổng hợp và miệng mấp máy."""
import math

import numpy as np

from app.cv.analyzer import GAZE_PITCH_DEG, GAZE_YAW_DEG, Analyzer, Schedule, derive_features
from app.cv.gaze import compute_gaze
from app.cv.types import CameraObservation, HeadPose
from app.streaming.frames import Frame
from app.streaming.sync import SyncedSet


def fake_face(dx=0.0, dy=0.0, roll_deg=0.0, lid=8.0):
    """Hai mắt rộng 40 px; mống mắt lệch (dx, dy) tỷ lệ theo bề rộng mắt; xoay cả mặt roll_deg."""
    pts = np.zeros((478, 2), np.float32)
    for (a, b, up, lo), cx, iris in (((33, 133, 159, 145), 120, 468), ((362, 263, 386, 374), 200, 473)):
        pts[a], pts[b] = (cx - 20, 100), (cx + 20, 100)
        pts[up], pts[lo] = (cx, 100 - lid), (cx, 100 + lid)
        pts[iris] = (cx + dx * 40, 100 + dy * 40)
    th = math.radians(roll_deg)
    R = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]], np.float32)
    c = np.array([160, 100], np.float32)
    return (pts - c) @ R.T + c


def test_iris_centered_is_zero():
    g = compute_gaze(fake_face())
    assert abs(g.x) < 1e-6 and abs(g.y) < 1e-6 and g.eyes_closed is False


def test_iris_direction_signs_and_roll_invariance():
    right = compute_gaze(fake_face(dx=0.1))
    assert right.x > 0.5                       # mống mắt lệch sang phải ảnh -> gaze_x dương
    down = compute_gaze(fake_face(dy=0.08))
    assert down.y < -0.3                       # mống mắt lệch xuống -> gaze_y âm
    tilted = compute_gaze(fake_face(dx=0.1, roll_deg=25))
    assert abs(tilted.x - right.x) < 1e-3      # nghiêng đầu không làm đổi tỷ lệ trong hệ trục mắt
    assert compute_gaze(fake_face(dx=0.5)).x == 1.0  # chặn trong [-1, 1]


def test_blendshapes_combined_and_blink():
    bs = {"eyeLookInLeft": 0.8, "eyeLookOutRight": 0.8, "eyeLookDownLeft": 0.6, "eyeLookDownRight": 0.6,
          "eyeBlinkLeft": 0.1, "eyeBlinkRight": 0.1, "jawOpen": 0.3}
    g = compute_gaze(fake_face(), bs)
    # mắt trái nhìn vào trong + mắt phải nhìn ra ngoài = nhìn về phía phải thí sinh = trái ảnh
    assert g.x < -0.4 and g.y < -0.4 and g.eyes_closed is False and g.jaw_open == 0.3
    closed = compute_gaze(fake_face(dx=0.2), {**bs, "eyeBlinkLeft": 0.9, "eyeBlinkRight": 0.9})
    assert closed.eyes_closed is True
    assert closed.x < 0  # mống mắt bị che -> bỏ qua, chỉ dùng blendshape
    assert compute_gaze(fake_face(lid=1.0)).eyes_closed is True  # không blendshape: dựa vào độ mở mí


def test_no_iris_landmarks_and_no_blend_gives_none():
    g = compute_gaze(np.zeros((468, 2), np.float32))
    assert g.x is None and g.y is None and g.eyes_closed is None


def test_derive_features_effective_angles():
    o = CameraObservation("main", 1.0, True, 640, 480)
    o.pose = HeadPose(10.0, -10.0, 0.0, gaze_x=-0.4, gaze_y=-1.0, eyes_closed=False, jaw_open=0.2)
    derive_features(o)
    f = o.feats
    assert f["pitch_eff"] == -10.0 - GAZE_PITCH_DEG and f["yaw_eff"] == 10.0 - 0.4 * GAZE_YAW_DEG
    assert f["gaze_down"] is True and f["eyes_closed"] is False and f["mouth_open"] == 0.2
    assert f["mouth_moving"] is None  # chưa đủ lịch sử
    # gaze không ước lượng được -> lùi về góc đầu; không có mặt -> None
    o2 = CameraObservation("main", 1.0, True, 640, 480)
    o2.pose = HeadPose(5.0, -3.0, 0.0)
    derive_features(o2)
    assert o2.feats["pitch_eff"] == -3.0 and o2.feats["gaze_down"] is None
    o3 = CameraObservation("main", 1.0, True, 640, 480)
    derive_features(o3)
    assert all(o3.feats[k] is None for k in ("gaze_x", "gaze_y", "pitch_eff", "eyes_closed", "mouth_open", "mouth_moving"))


class JawPose:
    """Giả lập Face Landmarker trả về chuỗi jawOpen cho trước (None = không thấy mặt)."""

    def __init__(self, seq):
        self.seq, self.k = list(seq), 0

    def estimate(self, img):
        v = self.seq[self.k]
        self.k += 1
        return [] if v is None else [HeadPose(0.0, 0.0, 0.0, jaw_open=v)]


def _run_jaw(seq):
    an = Analyzer(None, JawPose(seq), None, None, Schedule())
    prev, feats = {}, []
    for k in range(len(seq)):
        f = Frame("main", k, 100 + k * 0.2, 100 + k * 0.2, b"")
        f._img = np.zeros((48, 64, 3), np.uint8)
        prev = an.analyze(SyncedSet(f.ts, {"main": f, "side": None}, {}), k, prev, cameras=("main",))
        feats.append(prev["main"].feats["mouth_moving"])
    return feats, prev["main"]


def test_mouth_moving_from_short_history():
    talking, last = _run_jaw([0.05, 0.3, 0.05, 0.3, 0.05, 0.3, 0.05, 0.3])
    assert talking[:2] == [None, None] and all(talking[2:])
    assert len(last.mouth_hist) <= 6  # chỉ giữ ~1 s ở 5 Hz
    still, _ = _run_jaw([0.1, 0.12, 0.11, 0.1, 0.12, 0.11])
    assert still[2:] == [False] * 4
    # mất mặt giữa chừng -> chuỗi bị ngắt, phải tích luỹ lại
    gap, _ = _run_jaw([0.05, 0.3, 0.05, None, 0.3, 0.05, 0.3])
    assert gap[3] is None and gap[4] is None and gap[5] is None and gap[6] is True
