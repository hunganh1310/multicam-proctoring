import numpy as np
import pytest

from app.cv.analyzer import derive_features
from app.cv.types import CameraObservation, Hand, HeadPose, ObjDet
from app.risk.engine import RiskEngine, level_of
from app.risk.rules import RULES_BY_TYPE, Context, ev_face_hidden, ev_look_away, ev_look_down, label_of
from app.streaming.sync import MAIN, SIDE


def obs(ts, main: dict | None, side: dict | None):
    out = {}
    for cam, feats in ((MAIN, main), (SIDE, side)):
        if feats is None:
            out[cam] = CameraObservation(cam, ts, available=False)
        else:
            o = CameraObservation(cam, ts, True, 640, 480)
            o.feats.update(feats)
            out[cam] = o
    return out


PRESENT = {"person_present": True, "face_present": True, "n_people": 1, "phone": 0.0, "book": 0.0}


def run(engine, seq, hz=5.0, t=1000.0):

    for main, side in seq:
        engine.update(t, obs(t, main, side))
        t += 1.0 / hz
    return t


def test_level_of():
    assert level_of({MAIN: True, SIDE: True}, None)[0] == 2
    assert level_of({MAIN: True, SIDE: None}, None)[0] == 1
    assert level_of({MAIN: True, SIDE: False}, None)[0] == 0.5
    assert level_of({MAIN: None, SIDE: True}, MAIN)[0] == 0


def test_phone_multi_view_is_faster_than_single():
    e2 = RiskEngine()
    phone = {**PRESENT, "phone": 0.8}
    run(e2, [(phone, phone)] * 4)  # 0.6 s ở cả hai camera
    assert [a.type for a in e2.alerts] == ["PHONE"]
    assert e2.alerts[0].multi_view

    e1 = RiskEngine()
    t = run(e1, [(phone, None)] * 4)  # chỉ 1 camera: chưa đủ 1.5 s
    assert e1.alerts == []
    run(e1, [(phone, None)] * 6, t=t)
    assert [a.type for a in e1.alerts] == ["PHONE"]
    assert not e1.alerts[0].multi_view


def test_absent_contested_by_side_camera():
    """Mất mặt ở camera chính (cúi đầu) nhưng camera phụ vẫn thấy người -> không báo vắng mặt sớm."""
    lost_face = {**PRESENT, "person_present": False, "face_present": False}
    side_sees = {**PRESENT}
    e = RiskEngine()
    run(e, [(lost_face, side_sees)] * 40)  # 8 s
    assert not [a for a in e.alerts if a.type == "ABSENT"]
    # chỉ dùng camera chính -> báo sau 5 s
    e1 = RiskEngine()
    run(e1, [(lost_face, None)] * 40)
    assert [a.type for a in e1.alerts] == ["ABSENT"]


def test_flicker_tolerated_and_episode_ends():
    e = RiskEngine()
    phone = {**PRESENT, "phone": 0.8}
    seq = ([(phone, None)] * 3 + [(PRESENT, None)]) * 3 + [(PRESENT, None)] * 15
    run(e, seq)
    assert len(e.alerts) == 1
    assert e.alerts[0].end_ts is not None


def test_identity_mismatch_needs_two_failures():
    e = RiskEngine(verify_threshold=0.36)
    assert e.verification(1.0, 0.2) is None
    a = e.verification(2.0, 0.1)
    assert a is not None and a.type == "IDENTITY_MISMATCH"
    assert e.verification(3.0, 0.8) is None


def test_look_away_requires_baseline_and_main():
    e = RiskEngine()
    e.set_baseline(0.0, 0.0)
    turned = {**PRESENT, "yaw": 45.0, "pitch": 0.0}
    run(e, [(turned, None)] * 25)
    assert [a.type for a in e.alerts] == ["LOOK_AWAY"]
    # nhìn xuống nhưng camera phụ thấy rõ hai tay -> chỉ báo sau ngưỡng contested (9 s)
    e2 = RiskEngine()
    e2.set_baseline(0.0, 0.0)
    down = {**PRESENT, "yaw": 0.0, "pitch": -35.0}
    run(e2, [(down, SIDE_CALM)] * 30)
    assert not e2.alerts


# ----------------------------------------------------------------------
# LOOK_DOWN: hướng nhìn tổng hợp (đầu + mắt) chúc xuống so với tư thế chuẩn
# ----------------------------------------------------------------------
DOWN = {**PRESENT, "yaw": 0.0, "pitch": -15.0, "yaw_eff": 0.0, "pitch_eff": -35.0}  # đầu cúi vừa + mắt nhìn xuống
SIDE_HOLDING = {**PRESENT, "n_hands": 2, "holding_object": True}
SIDE_CALM = {**PRESENT, "n_hands": 2, "holding_object": False}
SIDE_ONE_HAND = {**PRESENT, "n_hands": 1, "holding_object": False}
SIDE_NO_HANDS = {**PRESENT, "n_hands": 0, "holding_object": False}


def _types(e):
    return [a.type for a in e.alerts]


def _engine():
    e = RiskEngine()
    e.set_baseline(0.0, 0.0)
    return e


def test_look_down_multi_view_confirmed_fast():
    e = _engine()
    run(e, [(DOWN, SIDE_HOLDING)] * 12)  # 2.4 s
    assert _types(e) == ["LOOK_DOWN"]
    assert e.alerts[0].multi_view and e.alerts[0].tier == "multi"


def test_look_down_single_camera_needs_longer():
    e = _engine()
    t = run(e, [(DOWN, None)] * 20)  # 4 s < t_single 5 s
    assert "LOOK_DOWN" not in _types(e)
    run(e, [(DOWN, None)] * 8, t=t)
    assert _types(e) == ["LOOK_DOWN"]
    assert e.alerts[0].tier == "single"


def test_look_down_contested_by_two_visible_hands():
    """Nhìn bàn phím/giấy nháp: camera phụ thấy rõ hai tay -> chỉ cảnh báo sau t_contested (12 s)."""
    e = _engine()
    t = run(e, [(DOWN, SIDE_CALM)] * 55)  # 11 s
    assert not e.alerts
    run(e, [(DOWN, SIDE_CALM)] * 10, t=t)
    assert _types(e) == ["LOOK_DOWN"] and e.alerts[0].tier == "contested"


def test_look_down_side_alone_is_not_enough():
    """Camera chính bắt buộc: mặt nhìn thẳng thì camera phụ thấy cầm vật không gây LOOK_DOWN."""
    e = _engine()
    straight = {**PRESENT, "yaw": 0.0, "pitch": 0.0, "yaw_eff": 0.0, "pitch_eff": 0.0}
    run(e, [(straight, SIDE_HOLDING)] * 40)
    assert "LOOK_DOWN" not in _types(e)


def test_eye_only_side_glance_triggers_look_away_not_look_down():
    e = _engine()
    eyes_side = {**PRESENT, "yaw": 10.0, "pitch": 0.0, "yaw_eff": 34.0, "pitch_eff": 0.0}
    run(e, [(eyes_side, None)] * 25)
    assert _types(e) == ["LOOK_AWAY"]


def test_no_face_means_unknown():
    e = _engine()
    noface = {**PRESENT, "yaw": None, "pitch": None, "yaw_eff": None, "pitch_eff": None}
    run(e, [(noface, SIDE_HOLDING)] * 40)
    assert "LOOK_DOWN" not in _types(e) and "LOOK_AWAY" not in _types(e)


# ----------------------------------------------------------------------
# GAZE_REPEATED: liếc nhanh rồi về, đếm trong cửa sổ 30 s
# ----------------------------------------------------------------------
STRAIGHT = {**PRESENT, "yaw": 0.0, "pitch": 0.0, "yaw_eff": 0.0, "pitch_eff": 0.0}
GLANCE = {**PRESENT, "yaw": 5.0, "pitch": 0.0, "yaw_eff": 25.0, "pitch_eff": 0.0}


def _glances(n, dev_ticks=3, gap_ticks=15, dev=GLANCE):
    seq = []
    for _ in range(n):
        seq += [(dev, None)] * dev_ticks + [(STRAIGHT, None)] * gap_ticks
    return seq


def test_gaze_repeated_fires_after_five_glances_then_escalates():
    e = _engine()
    t = run(e, _glances(4))
    assert "GAZE_REPEATED" not in _types(e)
    t = run(e, _glances(1), t=t)
    g = [a for a in e.alerts if a.type == "GAZE_REPEATED"]
    assert len(g) == 1 and g[0].severity == "low" and g[0].details["glances"] == 5
    assert g[0].start_ts < g[0].alert_ts
    run(e, _glances(5), t=t)  # tái diễn trong 120 s -> medium
    g = [a for a in e.alerts if a.type == "GAZE_REPEATED"]
    assert [a.severity for a in g] == ["low", "medium"]
    assert "LOOK_AWAY" not in _types(e)  # từng lần liếc quá ngắn cho LOOK_AWAY


def test_gaze_repeated_ignores_long_looks_noise_and_spread_out_glances():
    e = _engine()
    run(e, _glances(5, dev_ticks=15))      # mỗi lần lệch 3 s > glance_max -> không phải liếc
    run(e, _glances(6, dev_ticks=1), t=2000.0)  # 1 mẫu đơn lẻ -> nhiễu
    run(e, _glances(5, gap_ticks=45), t=3000.0)  # cách nhau ~9.6 s -> chỉ 3-4 lần trong 30 s
    assert "GAZE_REPEATED" not in _types(e)


def test_gaze_repeated_face_lost_cancels_glance():
    e = _engine()
    noface = {**PRESENT, "yaw": None, "pitch": None, "yaw_eff": None, "pitch_eff": None}
    seq = []
    for _ in range(6):
        seq += [(GLANCE, None)] * 3 + [(noface, None)] + [(STRAIGHT, None)] * 15
    run(e, seq)
    assert "GAZE_REPEATED" not in _types(e)


# ----------------------------------------------------------------------
# Camera phụ: chỉ dựa vào số tay thấy được, vật cầm và điện thoại (không cần mép bàn)
# ----------------------------------------------------------------------
def _side_ev(fn, side, main=DOWN):
    return fn(obs(1.0, main, side), Context(base_yaw=0.0, base_pitch=0.0))[SIDE]


def test_side_evidence_for_look_rules_keeps_three_values():
    side_phone = {**SIDE_CALM, "phone": 0.8}
    #                 cầm vật        điện thoại   hai tay     một tay        không thấy tay
    sides = (SIDE_HOLDING, side_phone, SIDE_CALM, SIDE_ONE_HAND, SIDE_NO_HANDS)
    assert [_side_ev(ev_look_down, s) for s in sides] == [True, True, False, None, None]
    assert [_side_ev(ev_look_away, s) for s in sides] == [True, True, False, False, None]


def test_look_down_side_without_hands_is_unknown_not_contested():
    """Camera phụ không thấy tay (góc đặt máy) -> như chỉ có một camera, báo sau t_single."""
    e = _engine()
    run(e, [(DOWN, SIDE_NO_HANDS)] * 28)  # 5.4 s
    assert _types(e) == ["LOOK_DOWN"] and e.alerts[0].tier == "single"


def test_hands_not_visible_never_alerts():
    e = _engine()
    run(e, [(STRAIGHT, SIDE_CALM)] * 10 + [(STRAIGHT, SIDE_NO_HANDS)] * 100)  # tay biến mất 20 s
    assert e.alerts == []


@pytest.mark.parametrize("typ,label", [
    ("HANDS_OFF_DESK", "Tay dưới gầm bàn/ngoài vùng bàn"),
    ("HAND_NEAR_FACE", "Tay đưa lên tai/miệng"),
    ("HOLDING_OBJECT", "Cầm vật thể trong tay"),
])
def test_retired_rules_keep_label_for_old_events(typ, label):
    assert typ not in RULES_BY_TYPE
    assert label_of(typ) == label


# ----------------------------------------------------------------------
# Từ kết quả thô (tay, vật thể) qua derive_features: chỉ PHONE/BOOK báo, không báo cử chỉ tay
# ----------------------------------------------------------------------
def _hand(x, y, size=80):
    pts = np.array([[x + (i % 5) * size / 4, y + (i // 5) * size / 4] for i in range(21)], np.float32)
    return Hand("Right", pts, 0.9)


def _run_raw(hands, objects, ticks=50):
    """Cả hai camera cùng thấy các kết quả thô này trong ticks/5 giây, thí sinh nhìn thẳng."""
    e, feats = _engine(), None
    for k in range(ticks):
        ts, view = 1000.0 + k / 5, {}
        for cam in (MAIN, SIDE):
            o = CameraObservation(cam, ts, True, 640, 480, hands=hands,
                                  objects=[ObjDet("person", 0.9, (150, 50, 500, 480)), *objects])
            if cam == MAIN:
                o.pose = HeadPose(0.0, 0.0, 0.0, mouth=(320, 180), ear_l=(260, 140), ear_r=(380, 140), face_width=120)
            derive_features(o)
            view[cam], feats = o, o.feats
        e.update(ts, view)
    return e, feats


def test_hand_on_face_does_not_alert():
    e, _ = _run_raw([_hand(290, 150)], [])  # tay che miệng 10 s
    assert e.alerts == []


def test_holding_uncertain_object_does_not_alert_but_is_side_evidence():
    e, feats = _run_raw([_hand(290, 300)], [ObjDet("phone", 0.30, (300, 310, 350, 370))])  # dưới ngưỡng PHONE 0.40
    assert feats["holding_object"] is True and feats["phone"] == 0
    assert e.alerts == []


@pytest.mark.parametrize("cls,typ", [("phone", "PHONE"), ("book", "BOOK")])
def test_held_phone_or_book_still_alerts(cls, typ):
    e, feats = _run_raw([_hand(290, 300)], [ObjDet(cls, 0.8, (300, 310, 350, 370))])
    assert feats["holding_object"] is True
    assert _types(e) == [typ] and e.alerts[0].multi_view


# ---------------------------------------------------------------- khoảng trống do mất mạng
def test_unobserved_hole_is_not_violation_time():
    phone = {**PRESENT, "phone": 0.8}
    e = RiskEngine()
    for ts in (1000.0, 1004.0, 1008.0):                                  # mỗi lần chỉ thoáng thấy, ở giữa mất mạng
        e.update(ts, obs(ts, phone, None))
    assert e.alerts == []
    run(e, [(phone, None)] * 9, t=1008.2)                                # thấy liên tục thật thì vẫn báo
    assert [(a.type, a.start_ts) for a in e.alerts] == [("PHONE", 1007.0)]  # 2 khoảng trống chỉ tính 0,5 s mỗi lần


@pytest.mark.parametrize("step", [1.0, 1.4, 3.0, 4.8])
def test_sparse_frames_still_raise_alerts(step):
    """Khung rất thưa (mạng yếu, cố ý bóp băng thông) không được làm luật im lặng."""
    seen = {**PRESENT, "person_present": False, "face_present": False, "phone": 0.8}
    e = RiskEngine()
    run(e, [(seen, None)] * int(120 / step), hz=1 / step)
    assert {"PHONE", "ABSENT"} <= {a.type for a in e.alerts}
    e = RiskEngine()                                                     # lúc thấy lúc không thì không báo
    run(e, [(seen, None), (PRESENT, None)] * int(60 / step), hz=1 / step)
    assert step < 3 or not e.alerts                                      # nhịp nhanh hơn vẫn nằm trong `gap` của luật


def test_hole_does_not_repeat_running_alert():
    absent = {**PRESENT, "person_present": False, "face_present": False}
    e = RiskEngine()
    t = run(e, [(absent, None)] * 30)
    assert len(e.alerts) == 1
    run(e, [(absent, None)] * 40, t=t + 4)
    assert len(e.alerts) == 1 and e.alerts[0].end_ts is None


# ---------------------------------------------------------------- cảnh báo từ dấu hiệu thoáng qua
def test_single_yolo_glitch_does_not_alert():
    """Một lần YOLO nhận nhầm được giữ lại vài vòng: cảnh báo từng phát ra khi hình đã hết dấu hiệu."""
    phone = {**PRESENT, "phone": 0.45}
    for held in (1, 3, 6):                                               # 6 vòng: lịch đã giãn gấp đôi vì quá tải
        for side in (None, PRESENT):
            e = RiskEngine()
            run(e, [(PRESENT, side)] * 10 + [(phone, side)] * held + [(PRESENT, side)] * 30)
            assert e.alerts == [], (held, side)
    e = RiskEngine()                                                     # điện thoại thật: thấy lại ở lần chạy sau thì vẫn báo
    run(e, [(phone, None)] * 3 + [(PRESENT, None)] * 3 + [(phone, None)] * 3)
    assert _types(e) == ["PHONE"]


# ---------------------------------------------------------------- camera phụ đặt sai hướng
def test_side_camera_not_seeing_candidate_is_not_absent():
    """Webcam thấy rõ mặt: từng báo "vắng mặt" mức cao sau 15 s."""
    empty = {**PRESENT, "person_present": False, "face_present": False, "n_people": 0}
    e = _engine()
    t = run(e, [(STRAIGHT, empty)] * 70)                                 # 14 s
    assert e.alerts == []
    t = run(e, [(STRAIGHT, empty)] * 80, t=t)
    assert [(a.type, a.severity) for a in e.alerts] == [("SIDE_NO_VIEW", "low")]
    run(e, [(empty, empty)] * 20, t=t)                                   # rời khỏi cả hai camera thì vẫn báo nhanh
    assert _types(e) == ["SIDE_NO_VIEW", "ABSENT"] and e.alerts[1].multi_view


def test_absent_still_reported_from_side_when_webcam_is_lost():
    e = _engine()
    run(e, [(None, {**PRESENT, "person_present": False, "face_present": False})] * 30)
    assert _types(e) == ["ABSENT"]


# ---------------------------------------------------------------- FACE_HIDDEN
HIDDEN = {**PRESENT, "face_present": False, "yaw": None, "pitch": None, "yaw_eff": None, "pitch_eff": None}


@pytest.mark.parametrize("side", [None, PRESENT, {**PRESENT, "face_present": False}])
def test_face_hidden_alerts_after_eight_seconds(side):
    e = _engine()
    t = run(e, [(HIDDEN, side)] * 40)                                    # 7,8 s
    assert e.alerts == []
    t = run(e, [(HIDDEN, side)] * 300, t=t)
    assert [(a.type, a.severity, a.cameras) for a in e.alerts] == [("FACE_HIDDEN", "medium", [MAIN])]
    run(e, [(STRAIGHT, side)] * 10, t=t)
    assert e.alerts[0].end_ts is not None


def test_face_hidden_tolerates_flicker_but_not_real_return():
    e = _engine()
    run(e, ([(HIDDEN, None)] * 12 + [(STRAIGHT, None)] * 2) * 4)         # bộ dò thoáng thấy mặt 0,4 s
    assert _types(e) == ["FACE_HIDDEN"]
    e = _engine()
    run(e, ([(HIDDEN, None)] * 25 + [(STRAIGHT, None)] * 15) * 4)        # cúi 5 s rồi ngẩng 3 s, lặp lại
    assert e.alerts == []


def test_face_hidden_needs_person_and_no_face_from_any_model():
    ctx = Context()
    def ev(main):
        return ev_face_hidden(obs(1.0, main, PRESENT), ctx)
    assert ev(HIDDEN) == {MAIN: True}
    assert ev({**HIDDEN, "yaw": 50.0}) == {MAIN: False}                  # YuNet sót, Face Landmarker vẫn thấy mặt
    assert ev({**HIDDEN, "person_present": False}) == {MAIN: None}       # không thấy ai: để ABSENT xét
    assert ev(None) == {}                                                # mất webcam: không biết
