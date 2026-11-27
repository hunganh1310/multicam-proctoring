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
    base_yaw: float | None = None
    base_pitch: float | None = None
    yaw_thr: float = 30.0
    pitch_down_thr: float = 22.0
    pitch_up_thr: float = 20.0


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
    return ev


def ev_multi_person(obs, ctx) -> Evidence:
    return {c: (True if (_feat(obs, c, "n_people") or 0) >= 2 else None) for c in obs if _avail(obs, c)}


def ev_look_away(obs, ctx) -> Evidence:
    ev: Evidence = {}
    if _avail(obs, MAIN):
        yaw, pitch = _feat(obs, MAIN, "yaw"), _feat(obs, MAIN, "pitch")
        if yaw is None or pitch is None or ctx.base_yaw is None:
            ev[MAIN] = None
        else:
            dy, dp = yaw - ctx.base_yaw, pitch - (ctx.base_pitch or 0.0)
            ev[MAIN] = abs(dy) > ctx.yaw_thr or dp < -ctx.pitch_down_thr or dp > ctx.pitch_up_thr
    if _avail(obs, SIDE):
        suspicious = bool(_feat(obs, SIDE, "hands_below_desk")) or bool(_feat(obs, SIDE, "holding_object")) or (
            (_feat(obs, SIDE, "phone") or 0) > 0
        )
        calm = (_feat(obs, SIDE, "hands_on_desk") or 0) >= 1 and not suspicious
        ev[SIDE] = True if suspicious else (False if calm else None)
    return ev


def ev_phone(obs, ctx) -> Evidence:
    return {c: (True if (_feat(obs, c, "phone") or 0) > 0 else None) for c in obs if _avail(obs, c)}


def ev_book(obs, ctx) -> Evidence:
    return {c: (True if (_feat(obs, c, "book") or 0) > 0 else None) for c in obs if _avail(obs, c)}


def ev_hand_near_face(obs, ctx) -> Evidence:
    ev: Evidence = {}
    if _avail(obs, MAIN):
        if _feat(obs, MAIN, "hand_near_face"):
            ev[MAIN] = True
        else:
            ev[MAIN] = False if _feat(obs, MAIN, "yaw") is not None else None
    if _avail(obs, SIDE):
        if _feat(obs, SIDE, "hand_near_face"):
            ev[SIDE] = True
        elif (_feat(obs, SIDE, "hands_on_desk") or 0) >= 2:
            ev[SIDE] = False  # cả hai tay đang trên bàn -> không thể đưa lên tai/miệng
        else:
            ev[SIDE] = None
    return ev


def ev_hands_off_desk(obs, ctx) -> Evidence:
    ev: Evidence = {}
    if _avail(obs, SIDE):
        off = _feat(obs, SIDE, "hands_off_desk")
        on = (_feat(obs, SIDE, "hands_on_desk") or 0) >= 1
        ev[SIDE] = True if off else (False if on else None)
    if _avail(obs, MAIN):
        ev[MAIN] = _feat(obs, MAIN, "hands_off_desk")  # True hoặc None
    return ev


def ev_holding(obs, ctx) -> Evidence:
    return {c: (True if _feat(obs, c, "holding_object") else None) for c in obs if _avail(obs, c)}


RULES: list[Rule] = [
    Rule("ABSENT", "Thí sinh vắng mặt", "high", 5.0, 3.0, 15.0, ev_absent, gap=1.5),
    Rule("MULTI_PERSON", "Có người thứ hai", "high", 3.0, 1.5, None, ev_multi_person),
    Rule("PHONE", "Phát hiện điện thoại", "high", 1.5, 0.6, None, ev_phone, gap=1.5),
    Rule("BOOK", "Phát hiện sách/tài liệu", "medium", 3.0, 1.5, None, ev_book, gap=1.5),
    Rule("LOOK_AWAY", "Quay đầu/nhìn ra ngoài lâu", "medium", 4.0, 2.0, 9.0, ev_look_away, primary=MAIN),
    Rule("HAND_NEAR_FACE", "Tay đưa lên tai/miệng", "medium", 4.0, 2.0, None, ev_hand_near_face),
    Rule("HANDS_OFF_DESK", "Tay dưới gầm bàn/ngoài vùng bàn", "medium", 5.0, 2.5, 12.0, ev_hands_off_desk, gap=1.5),
    Rule("HOLDING_OBJECT", "Cầm vật thể trong tay", "medium", 2.0, 1.0, None, ev_holding, gap=1.5),
]
RULES_BY_TYPE = {r.type: r for r in RULES}

# Các sự kiện tức thời (không qua máy trạng thái thời gian)
INSTANT_LABELS = {
    "IDENTITY_MISMATCH": ("Khuôn mặt không khớp danh tính", "high"),
    "TAB_SWITCH": ("Rời khỏi tab bài thi", "low"),
    "FULLSCREEN_EXIT": ("Thoát chế độ toàn màn hình", "low"),
    "CAMERA_LOST": ("Mất kết nối camera", "medium"),
}

SEVERITY_WEIGHT = {"high": 25.0, "medium": 12.0, "low": 5.0}
MULTI_VIEW_BONUS = 1.3


def label_of(event_type: str) -> str:
    if event_type in RULES_BY_TYPE:
        return RULES_BY_TYPE[event_type].label
    return INSTANT_LABELS.get(event_type, (event_type, "low"))[0]
