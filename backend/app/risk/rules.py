"""Định nghĩa luật cho từng loại hành vi.

Mỗi luật có một hàm *evidence* trả về, cho từng camera, một trong ba giá trị:
  True  – camera này thấy dấu hiệu của hành vi
  False – camera này quan sát được và có bằng chứng *phản bác* hành vi
  None  – camera không có thông tin (mất khung, bị che, hoặc vắng mặt không mang ý nghĩa)

Từ đó engine tính *mức xác nhận* (level) tại mỗi thời điểm:
  2   – ít nhất hai camera cùng xác nhận            -> ngưỡng thời gian t_multi (ngắn)
  1   – một camera xác nhận, không camera nào phản bác -> t_single
  0.5 – một camera xác nhận nhưng camera khác phản bác -> t_contested (dài, hoặc không cảnh báo)
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..cv.types import CameraObservation
from ..streaming.sync import MAIN, SIDE

Evidence = dict[str, bool | None]


@dataclass
class Context:
    """Tư thế chuẩn + ngưỡng góc. Mọi góc là hướng nhìn TỔNG HỢP (đầu + mắt, đặc trưng
    `yaw_eff`/`pitch_eff`; thiếu thì lùi về góc đầu), tính bằng độ, pitch dương = ngẩng lên."""

    base_yaw: float | None = None
    base_pitch: float | None = None
    yaw_thr: float = 30.0          # LOOK_AWAY: |Δyaw| vượt ngưỡng (trái/phải)
    pitch_up_thr: float = 20.0     # LOOK_AWAY: Δpitch > ngưỡng (nhìn lên)
    pitch_down_thr: float = 25.0   # LOOK_DOWN: Δpitch < -ngưỡng (nhìn xuống dưới bàn/đùi)
    # Liếc mắt lặp lại (GAZE_REPEATED, xử lý trong engine.GlanceCounter)
    glance_yaw_thr: float = 18.0
    glance_down_thr: float = 18.0
    glance_min_s: float = 0.15     # ngắn hơn -> coi là nhiễu (1 mẫu ở 5 Hz)
    glance_max_s: float = 2.5      # dài hơn -> không phải "liếc" (để LOOK_* xử lý)
    glance_window_s: float = 30.0
    glance_count: int = 5          # số lần liếc trong cửa sổ để cảnh báo
    max_hole_s: float = 1.2        # hai lần quan sát cách nhau quá mức này -> có khoảng không biết chuyện gì xảy ra
    hole_credit_s: float = 0.5     # khoảng trống đó chỉ được tính bấy nhiêu giây vào thời gian vi phạm
    glance_escalate_s: float = 120.0  # cảnh báo lặp lại trong khoảng này -> severity medium


@dataclass
class Rule:
    type: str
    label: str
    severity: str
    t_single: float
    t_multi: float
    t_contested: float | None
    evidence: Callable[[dict[str, CameraObservation], Context], Evidence]
    primary: str | None = None     # nếu đặt, camera này bắt buộc phải xác nhận
    gap: float = 1.0               # dung sai ngắt quãng (giây) trước khi coi là kết thúc


def _feat(obs: dict[str, CameraObservation], cam: str, key: str):
    o = obs.get(cam)
    if o is None or not o.available:
        return None
    return o.feats.get(key)


def _avail(obs, cam) -> bool:
    o = obs.get(cam)
    return o is not None and o.available


# ----------------------------------------------------------------------
def ev_absent(obs, ctx) -> Evidence:
    ev: Evidence = {}
    if _avail(obs, MAIN):
        ev[MAIN] = True if not _feat(obs, MAIN, "person_present") else (False if _feat(obs, MAIN, "face_present") else None)
    if _avail(obs, SIDE):
        ev[SIDE] = not bool(_feat(obs, SIDE, "person_present"))
        if ev[SIDE] and ev.get(MAIN) is False:
            ev[SIDE] = None  # webcam thấy rõ mặt: camera phụ đặt sai hướng (SIDE_NO_VIEW), không phải vắng mặt
    return ev


def ev_face_hidden(obs, ctx) -> Evidence:
    """Webcam thấy người mà không thấy mặt: quay lưng, che mặt, cúi gập đầu. Khi đó không xét được hướng nhìn và danh
    tính. Chỉ webcam cho biết điều này; không thấy cả người thì để ABSENT xét."""
    if not _avail(obs, MAIN):
        return {}
    # YuNet bỏ sót mà Face Landmarker vẫn bắt được mặt (có góc đầu) thì vẫn là thấy mặt
    if _feat(obs, MAIN, "face_present") or _feat(obs, MAIN, "yaw") is not None:
        return {MAIN: False}
    return {MAIN: True if _feat(obs, MAIN, "person_present") else None}


def ev_side_no_view(obs, ctx) -> Evidence:
    """Webcam thấy mặt mà camera phụ không thấy người: camera phụ bị xoay hoặc đặt sai hướng."""
    if not (_avail(obs, SIDE) and _feat(obs, MAIN, "face_present")):
        return {}
    return {SIDE: not _feat(obs, SIDE, "person_present")}


def ev_multi_person(obs, ctx) -> Evidence:
    return {c: (True if (_feat(obs, c, "n_people") or 0) >= 2 else None) for c in obs if _avail(obs, c)}


def gaze_angles(obs: dict[str, CameraObservation]) -> tuple[float | None, float | None]:
    """(yaw, pitch) hướng nhìn tổng hợp của camera chính; lùi về góc đầu nếu thiếu gaze."""
    yaw = _feat(obs, MAIN, "yaw_eff")
    pitch = _feat(obs, MAIN, "pitch_eff")
    if yaw is None:
        yaw = _feat(obs, MAIN, "yaw")
    if pitch is None:
        pitch = _feat(obs, MAIN, "pitch")
    return yaw, pitch


def gaze_delta(obs, ctx) -> tuple[float, float] | None:
    """Độ lệch (Δyaw, Δpitch) so với tư thế chuẩn; None nếu chưa có chuẩn hoặc không thấy mặt."""
    yaw, pitch = gaze_angles(obs)
    if yaw is None or pitch is None or ctx.base_yaw is None:
        return None
    return yaw - ctx.base_yaw, pitch - (ctx.base_pitch or 0.0)


def _side_n_hands(obs) -> int:
    return _feat(obs, SIDE, "n_hands") or 0


def _side_hands(obs) -> bool | None:
    """Camera phụ: cầm vật/có điện thoại (True), thấy tay và không có gì khả nghi (False),
    không thấy tay nào (None: có thể do góc đặt máy, không suy ra được gì)."""
    if _feat(obs, SIDE, "holding_object") or (_feat(obs, SIDE, "phone") or 0) > 0:
        return True
    return False if _side_n_hands(obs) >= 1 else None


def ev_look_away(obs, ctx) -> Evidence:
    """Quay đầu/liếc mắt sang trái, phải hoặc nhìn lên (nhìn xuống tách thành LOOK_DOWN)."""
    ev: Evidence = {}
    if _avail(obs, MAIN):
        d = gaze_delta(obs, ctx)
        ev[MAIN] = None if d is None else (abs(d[0]) > ctx.yaw_thr or d[1] > ctx.pitch_up_thr)
    if _avail(obs, SIDE):
        ev[SIDE] = _side_hands(obs)
    return ev


def ev_look_down(obs, ctx) -> Evidence:
    """Nhìn xuống dưới (bàn/đùi): đầu + mắt cùng chúc xuống so với tư thế chuẩn.

    Camera phụ phân biệt với nhìn bàn phím/giấy nháp: thấy rõ cả hai tay, không cầm vật,
    không có điện thoại -> phản bác; cầm vật / có điện thoại -> xác nhận; thấy thiếu tay -> không biết.
    """
    ev: Evidence = {}
    if _avail(obs, MAIN):
        d = gaze_delta(obs, ctx)
        ev[MAIN] = None if d is None else d[1] < -ctx.pitch_down_thr
    if _avail(obs, SIDE):
        hands = _side_hands(obs)
        if hands is True:
            ev[SIDE] = True
        elif _side_n_hands(obs) >= 2:
            ev[SIDE] = False
        else:
            ev[SIDE] = None
    return ev


def ev_phone(obs, ctx) -> Evidence:
    return {c: (True if (_feat(obs, c, "phone") or 0) > 0 else None) for c in obs if _avail(obs, c)}


def ev_book(obs, ctx) -> Evidence:
    return {c: (True if (_feat(obs, c, "book") or 0) > 0 else None) for c in obs if _avail(obs, c)}


RULES: list[Rule] = [
    Rule("ABSENT", "Thí sinh vắng mặt", "high", 5.0, 3.0, 15.0, ev_absent, gap=1.5),
    Rule("FACE_HIDDEN", "Không thấy mặt thí sinh", "medium", 8.0, 8.0, None, ev_face_hidden, primary=MAIN, gap=1.5),
    Rule("SIDE_NO_VIEW", "Camera phụ không thấy thí sinh", "low", 15.0, 15.0, None, ev_side_no_view, gap=1.5),
    Rule("MULTI_PERSON", "Có người thứ hai", "high", 3.0, 1.5, None, ev_multi_person),
    Rule("PHONE", "Phát hiện điện thoại", "high", 1.5, 0.6, None, ev_phone, gap=1.5),
    Rule("BOOK", "Phát hiện sách/tài liệu", "medium", 3.0, 1.5, None, ev_book, gap=1.5),
    Rule("LOOK_DOWN", "Nhìn xuống dưới bàn/đùi lâu", "medium", 5.0, 2.0, 12.0, ev_look_down, primary=MAIN),
    Rule("LOOK_AWAY", "Quay đầu/liếc mắt ra ngoài lâu", "medium", 4.0, 2.0, 9.0, ev_look_away, primary=MAIN),
]
RULES_BY_TYPE = {r.type: r for r in RULES}

# Các sự kiện tức thời (không qua máy trạng thái thời gian)
INSTANT_LABELS = {
    "IDENTITY_MISMATCH": ("Khuôn mặt không khớp danh tính", "high"),
    "TAB_SWITCH": ("Rời khỏi tab bài thi", "low"),
    "FULLSCREEN_EXIT": ("Thoát chế độ toàn màn hình", "low"),
    "CAMERA_LOST": ("Mất kết nối camera", "medium"),
    # Sự kiện âm thanh (máy trạng thái riêng ở app/audio/monitor.py, phát qua engine.instant, cameras=["mic"])
    "LOUD_NOISE": ("Tiếng ồn lớn (tạm dừng bài thi)", "low"),
    "LOUD_SPEECH": ("Nói to (nhắc chỉ đọc nhỏ)", "low"),
    "OTHER_VOICE": ("Có giọng nói nhưng thí sinh không mấp máy miệng", "medium"),
    "MIC_LOST": ("Mất tín hiệu micro", "medium"),
}

# Sự kiện theo mẫu hành vi (đếm trong cửa sổ thời gian, xử lý riêng trong engine)
PATTERN_LABELS = {
    "GAZE_REPEATED": ("Liếc mắt ra ngoài lặp lại", "low"),  # lên "medium" nếu tái diễn
}

# Luật đã bỏ: không còn phát sự kiện mới, chỉ giữ nhãn để hiển thị sự kiện cũ trong CSDL
RETIRED_LABELS = {
    "HANDS_OFF_DESK": "Tay dưới gầm bàn/ngoài vùng bàn",
    "HAND_NEAR_FACE": "Tay đưa lên tai/miệng",
    "HOLDING_OBJECT": "Cầm vật thể trong tay",
}

SEVERITY_WEIGHT = {"high": 25.0, "medium": 12.0, "low": 5.0}
MULTI_VIEW_BONUS = 1.3


def label_of(event_type: str) -> str:
    if event_type in RULES_BY_TYPE:
        return RULES_BY_TYPE[event_type].label
    if event_type in PATTERN_LABELS:
        return PATTERN_LABELS[event_type][0]
    if event_type in RETIRED_LABELS:
        return RETIRED_LABELS[event_type]
    return INSTANT_LABELS.get(event_type, (event_type, "low"))[0]
