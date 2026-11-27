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
