from app.risk.rules import RETIRED_LABELS
from eval.evaluate import aggregate, match, prf


def test_match_counts_tp_fp_fn_and_duplicates():
    labels = [{"type": "PHONE", "start": 10, "end": 15}, {"type": "PHONE", "start": 40, "end": 45}]
    events = [
        {"type": "PHONE", "alert_ts": 11.5},   # TP
        {"type": "PHONE", "alert_ts": 13.0},   # trùng nhãn đã ghép -> bỏ qua
        {"type": "PHONE", "alert_ts": 25.0},   # FP
        {"type": "BOOK", "alert_ts": 41.0},    # FP (sai loại)
    ]
    st = match(events, labels)
    assert (st["PHONE"]["tp"], st["PHONE"]["fp"], st["PHONE"]["fn"]) == (1, 1, 1)
    assert st["BOOK"]["fp"] == 1
    assert st["PHONE"]["latency"] == [1.5]


def test_prf():
    assert prf(0, 0, 0) == (0.0, 0.0, 0.0)
    p, r, f = prf(8, 2, 2)
    assert abs(p - 0.8) < 1e-9 and abs(r - 0.8) < 1e-9 and abs(f - 0.8) < 1e-9


def test_aggregate_two_modes():
    res = [{
        "duration": 120.0,
        "labels": [{"type": "PHONE", "start": 10, "end": 15}],
        "events": {"main": [{"type": "PHONE", "alert_ts": 12}, {"type": "ABSENT", "alert_ts": 50}],
                   "main+side": [{"type": "PHONE", "alert_ts": 11}]},
    }]
    agg = aggregate(res)
    assert agg["main"]["total"]["fp"] == 1 and agg["main+side"]["total"]["fp"] == 0
    assert abs(agg["main"]["total"]["fa_per_min"] - 0.5) < 1e-9


def test_retired_rule_labels_are_ignored():
    """labels.csv cũ còn nhãn của luật đã bỏ: không tính là bỏ sót, cũng không tính báo động nhầm."""
    res = [{
        "duration": 60.0,
        "labels": [{"type": t, "start": 10, "end": 20} for t in RETIRED_LABELS] + [{"type": "PHONE", "start": 30, "end": 35}],
        "events": {"main": [{"type": "PHONE", "alert_ts": 31}] + [{"type": t, "alert_ts": 50} for t in RETIRED_LABELS]},
    }]
    assert set(RETIRED_LABELS) == {"HANDS_OFF_DESK", "HAND_NEAR_FACE", "HOLDING_OBJECT"}
    t = aggregate(res)["main"]["total"]
    assert (t["tp"], t["fp"], t["fn"]) == (1, 0, 0)


def test_new_behaviors_are_scored():
    labels = [{"type": "LOOK_DOWN", "start": 10, "end": 20}, {"type": "GAZE_REPEATED", "start": 30, "end": 60}]
    events = [{"type": "LOOK_DOWN", "alert_ts": 15}, {"type": "GAZE_REPEATED", "alert_ts": 50},
              {"type": "GAZE_REPEATED", "alert_ts": 58}]
    st = match(events, labels)
    assert st["LOOK_DOWN"]["tp"] == 1 and st["GAZE_REPEATED"]["tp"] == 1 and st["GAZE_REPEATED"]["fp"] == 0
