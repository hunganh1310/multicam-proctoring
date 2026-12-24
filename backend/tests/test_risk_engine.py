from app.cv.types import CameraObservation
from app.risk.engine import RiskEngine, level_of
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
    # nhìn xuống nhưng camera phụ thấy tay trên bàn -> chỉ báo sau ngưỡng contested (9 s)
    e2 = RiskEngine()
    e2.set_baseline(0.0, 0.0)
    down = {**PRESENT, "yaw": 0.0, "pitch": -35.0}
    calm = {**PRESENT, "hands_on_desk": 2, "hands_below_desk": False, "holding_object": False}
    run(e2, [(down, calm)] * 30)
    assert not e2.alerts


# ----------------------------------------------------------------------
# LOOK_DOWN: hướng nhìn tổng hợp (đầu + mắt) chúc xuống so với tư thế chuẩn
# ----------------------------------------------------------------------
DOWN = {**PRESENT, "yaw": 0.0, "pitch": -15.0, "yaw_eff": 0.0, "pitch_eff": -35.0}  # đầu cúi vừa + mắt nhìn xuống
SIDE_BELOW = {**PRESENT, "hands_on_desk": 0, "hands_below_desk": True, "holding_object": False}
SIDE_CALM = {**PRESENT, "hands_on_desk": 2, "hands_below_desk": False, "holding_object": False}


def _types(e):
    return [a.type for a in e.alerts]


def _engine():
    e = RiskEngine()
    e.set_baseline(0.0, 0.0)
    return e


def test_look_down_multi_view_confirmed_fast():
    e = _engine()
    run(e, [(DOWN, SIDE_BELOW)] * 12)  # 2.4 s
    assert _types(e) == ["LOOK_DOWN"]
    assert e.alerts[0].multi_view and e.alerts[0].tier == "multi"


def test_look_down_single_camera_needs_longer():
    e = _engine()
    t = run(e, [(DOWN, None)] * 20)  # 4 s < t_single 5 s
    assert "LOOK_DOWN" not in _types(e)
    run(e, [(DOWN, None)] * 8, t=t)
    assert _types(e) == ["LOOK_DOWN"]
    assert e.alerts[0].tier == "single"


def test_look_down_contested_by_hands_on_desk():
    """Nhìn bàn phím/giấy nháp: hai tay trên bàn -> chỉ cảnh báo sau t_contested (12 s)."""
    e = _engine()
    t = run(e, [(DOWN, SIDE_CALM)] * 55)  # 11 s
    assert not e.alerts
    run(e, [(DOWN, SIDE_CALM)] * 10, t=t)
    assert _types(e) == ["LOOK_DOWN"] and e.alerts[0].tier == "contested"


def test_look_down_side_alone_is_not_enough():
    """Camera chính bắt buộc: mặt nhìn thẳng thì camera phụ thấy tay dưới bàn không gây LOOK_DOWN."""
    e = _engine()
    straight = {**PRESENT, "yaw": 0.0, "pitch": 0.0, "yaw_eff": 0.0, "pitch_eff": 0.0}
    run(e, [(straight, SIDE_BELOW)] * 40)
    assert "LOOK_DOWN" not in _types(e)


def test_eye_only_side_glance_triggers_look_away_not_look_down():
    e = _engine()
    eyes_side = {**PRESENT, "yaw": 10.0, "pitch": 0.0, "yaw_eff": 34.0, "pitch_eff": 0.0}
    run(e, [(eyes_side, None)] * 25)
    assert _types(e) == ["LOOK_AWAY"]


def test_no_face_means_unknown():
    e = _engine()
    noface = {**PRESENT, "yaw": None, "pitch": None, "yaw_eff": None, "pitch_eff": None}
    run(e, [(noface, SIDE_BELOW)] * 40)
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


# ---------------------------------------------------------------- tay dưới gầm bàn
SIDE_NO_HANDS = {**PRESENT, "hands_on_desk": 0, "hands_below_desk": False, "hands_off_desk": True}
SIDE_ON_DESK = {**PRESENT, "hands_on_desk": 2, "hands_below_desk": False, "hands_off_desk": False}


def test_hands_off_desk_needs_camera_that_can_see_hands():
    """Camera phụ chưa từng thấy tay (đặt sai góc) -> "không biết", không được báo."""
    e = RiskEngine()
    t = run(e, [(PRESENT, SIDE_NO_HANDS)] * 100)  # 20 s
    assert e.alerts == []
    # đã thấy tay trên bàn rồi tay biến mất -> báo sau 5 s
    t = run(e, [(PRESENT, SIDE_ON_DESK)] * 5, t=t)
    run(e, [(PRESENT, SIDE_NO_HANDS)] * 30, t=t)
    assert [a.type for a in e.alerts] == ["HANDS_OFF_DESK"]


def test_hands_below_desk_line_alerts_without_prior_hands():
    e = RiskEngine()
    below = {**PRESENT, "hands_on_desk": 0, "hands_below_desk": True, "hands_off_desk": True}
    run(e, [(PRESENT, below)] * 30)
    assert "HANDS_OFF_DESK" in [a.type for a in e.alerts]
