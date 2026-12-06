"""Ước lượng hướng nhìn của mắt (gaze) từ đầu ra của MediaPipe Face Landmarker.

Không dùng mô hình mới: kết hợp hai nguồn có sẵn trong cùng một lần suy luận
  * blendshapes `eyeLook{In,Out,Up,Down}{Left,Right}` và `eyeBlink*` (quy ước ARKit:
    Left/Right là mắt trái/phải *của thí sinh*; đã kiểm chứng trên ảnh lật ngang),
  * vị trí tâm mống mắt (điểm 468, 473) so với hai khoé mắt và hai mí mắt.

Quy ước dấu (cùng quy ước với HeadPose để cộng được với góc đầu):
  gaze_x > 0  : mắt nhìn sang PHẢI của ảnh (giống yaw > 0)
  gaze_y > 0  : mắt nhìn LÊN (giống pitch > 0)
Giá trị chuẩn hoá trong [-1, 1]; ±1 ứng với mắt liếc gần hết cỡ.
Module chỉ dùng numpy để kiểm thử được bằng điểm mốc giả.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

# Điểm mốc lưới 478 điểm. Mỗi mắt: (khoé phía trái ảnh, khoé phía phải ảnh, mí trên, mí dưới)
EYE_R = (33, 133, 159, 145)    # mắt phải của thí sinh (nằm bên trái ảnh)
EYE_L = (362, 263, 386, 374)   # mắt trái của thí sinh (nằm bên phải ảnh)
IRIS_CENTERS = (468, 473)

IRIS_X_RANGE = 0.15    # độ lệch tỷ lệ ngang của mống mắt (so với 0.5) ứng với gaze_x = ±1
IRIS_Y_RANGE = 0.25    # độ lệch tỷ lệ dọc (so với 0.5, giữa hai mí) ứng với gaze_y = ±1
BS_RANGE = 0.6         # độ chênh blendshape ứng với ±1
W_BLEND = 0.5          # trọng số blendshape khi có cả hai nguồn
BLINK_CLOSED = 0.55    # eyeBlink trung bình >= ngưỡng -> nhắm mắt
OPEN_CLOSED = 0.12     # (dự phòng khi không có blendshape) độ mở mí / bề rộng mắt


@dataclass
class Gaze:
    x: float | None
    y: float | None
    eyes_closed: bool | None
    blink: float | None = None
    jaw_open: float | None = None


def _clip(v: float) -> float:
    return float(max(-1.0, min(1.0, v)))


def _eye_ratios(pts: np.ndarray, eye: tuple[int, int, int, int], iris: np.ndarray):
    """Tỷ lệ vị trí mống mắt trong hệ trục của mắt (chịu được nghiêng đầu).

    Trả về (rh, rv, openness): rh 0 = khoé trái ảnh, 1 = khoé phải ảnh; rv 0 = mí trên,
    1 = mí dưới (None nếu mắt gần nhắm); openness = độ mở mí / bề rộng mắt.
    """
    a, b, up, lo = (pts[k] for k in eye)
    u = b - a
    L = float(np.hypot(*u))
    if L < 1e-6:
        return None
    u = u / L
    v = np.array([-u[1], u[0]])       # vuông góc, hướng xuống dưới ảnh
    rel = iris - a
    rh = float(np.dot(rel, u)) / L
    pu, pl = float(np.dot(up - a, v)), float(np.dot(lo - a, v))
    opening = pl - pu
    rv = (float(np.dot(rel, v)) - pu) / opening if opening > 0.08 * L else None
    return rh, rv, opening / L


def compute_gaze(pts: np.ndarray, blend: Mapping[str, float] | None = None) -> Gaze:
    """pts: (N, 2) toạ độ pixel của điểm mốc mặt (cần N >= 478 cho mống mắt)."""
    gx_i = gy_i = None
    openness = None
    if pts.shape[0] >= 478:
        irises = [pts[k] for k in IRIS_CENTERS]
        rhs, rvs, opens = [], [], []
        for eye in (EYE_R, EYE_L):
            center = (pts[eye[0]] + pts[eye[1]]) / 2
            iris = min(irises, key=lambda p: float(np.hypot(*(p - center))))  # không phụ thuộc thứ tự chỉ số
            r = _eye_ratios(pts, eye, iris)
            if r is None:
                continue
            rhs.append(r[0])
            opens.append(r[2])
            if r[1] is not None:
                rvs.append(r[1])
        if rhs:
            gx_i = _clip((float(np.mean(rhs)) - 0.5) / IRIS_X_RANGE)
            openness = float(np.mean(opens))
        if rvs:
            gy_i = _clip((0.5 - float(np.mean(rvs))) / IRIS_Y_RANGE)

    gx_b = gy_b = blink = jaw = None
    if blend:
        g = lambda k: float(blend.get(k, 0.0))  # noqa: E731
        # Mắt trái nhìn ra ngoài + mắt phải nhìn vào trong = nhìn về phía trái thí sinh = phải ảnh
        gx_b = _clip(((g("eyeLookOutLeft") + g("eyeLookInRight")) - (g("eyeLookInLeft") + g("eyeLookOutRight"))) / 2 / BS_RANGE)
        gy_b = _clip(((g("eyeLookUpLeft") + g("eyeLookUpRight")) - (g("eyeLookDownLeft") + g("eyeLookDownRight"))) / 2 / BS_RANGE)
        blink = (g("eyeBlinkLeft") + g("eyeBlinkRight")) / 2
        jaw = g("jawOpen") if "jawOpen" in blend else None

    if blink is not None:
        closed: bool | None = blink >= BLINK_CLOSED
    elif openness is not None:
        closed = openness < OPEN_CLOSED
    else:
        closed = None

    if closed:
        # Mống mắt bị mí che -> chỉ tin blendshape (nhìn xuống sâu cũng làm eyeBlink tăng)
        gx_i = gy_i = None

    def mix(b, i):
        if b is not None and i is not None:
            return _clip(W_BLEND * b + (1 - W_BLEND) * i)
        return b if b is not None else i

    return Gaze(mix(gx_b, gx_i), mix(gy_b, gy_i), closed, blink, jaw)
