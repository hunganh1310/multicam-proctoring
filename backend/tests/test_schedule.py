"""Lịch chạy theo tần suất: mỗi module chạy đúng một lần sau mỗi `every` vòng."""
import numpy as np

from app.cv.analyzer import Analyzer, LoadGovernor, Schedule
from app.streaming.frames import Frame
from app.streaming.sync import SyncedSet


class Counter:
    def __init__(self):
        self.n = 0

    def detect(self, img):
        self.n += 1
        return []

    estimate = detect


def _frame(cam, k):
    f = Frame(cam, k, 100 + k * 0.2, 100 + k * 0.2, b"")
    f._img = np.zeros((48, 64, 3), np.uint8)
    return f


def test_yolo_runs_every_third_tick():
    face, pose, hands, yolo = Counter(), Counter(), Counter(), Counter()
    an = Analyzer(face, pose, hands, yolo, Schedule(1, 1, 1, 3))
    prev = {}
    for k in range(30):
        syn = SyncedSet(100 + k * 0.2, {"main": _frame("main", k), "side": _frame("side", k)}, {})
        prev = an.analyze(syn, k, prev)
    assert face.n == 30 + 15 and pose.n == 30   # webcam mỗi vòng, camera phụ cách vòng
    assert hands.n == 30                         # chỉ camera phụ
    assert yolo.n == 20                          # 2 camera x 10 lần
    assert prev["main"].feats["n_hands"] is None and prev["side"].feats["n_hands"] == 0  # không biết ≠ không có


def test_overload_halves_secondary_modules():
    face, pose, hands, yolo = Counter(), Counter(), Counter(), Counter()
    an = Analyzer(face, pose, hands, yolo, Schedule(1, 1, 1, 3))
    an.governor.stride = 2
    prev = {}
    for k in range(24):
        prev = an.analyze(SyncedSet(100 + k * 0.2, {"main": _frame("main", k), "side": _frame("side", k)}, {}), k, prev)
    assert pose.n == 24 and face.n == 24 + 6 and hands.n == 12 and yolo.n == 2 * 4


def test_governor_reacts_slowly_and_recovers():
    g = LoadGovernor()
    t = 0.0
    for _ in range(3):                       # một vòng chậm lẻ tẻ không làm giãn lịch
        g.report(2.0, t := t + 0.2)
    assert g.stride == 1
    for _ in range(50):
        g.report(1.2, t := t + 0.2)
    assert g.stride == 2
    for _ in range(50):
        g.report(0.7, t := t + 0.2)          # vừa đủ tải: giữ nguyên, không dao động
    assert g.stride == 2
    for _ in range(50):
        g.report(0.3, t := t + 0.2)
    assert g.stride == 1


def test_same_frame_is_not_analyzed_twice():
    yolo, hands = Counter(), Counter()
    an = Analyzer(None, None, hands, yolo, Schedule(1, 1, 1, 1))
    side = _frame("side", 0)
    a = an.analyze(SyncedSet(100, {"main": _frame("main", 0), "side": side}, {}), 0, {})
    b = an.analyze(SyncedSet(100.2, {"main": _frame("main", 1), "side": side}, {}), 1, a)
    assert yolo.n == 3 and hands.n == 1 and b["side"].feats == a["side"].feats and not b["side"].fresh


def test_rerun_when_previous_result_too_old():
    yolo = Counter()
    an = Analyzer(None, None, None, yolo, Schedule(1, 1, 1, 3, max_age=0.5))
    prev = {}
    for k in range(6):
        # khoảng cách 1 s giữa các vòng > max_age -> phải chạy lại mỗi vòng
        f = Frame("main", k, 100 + k, 100 + k, b"")
        f._img = np.zeros((48, 64, 3), np.uint8)
        prev = an.analyze(SyncedSet(100 + k, {"main": f, "side": None}, {}), k, prev)
    assert yolo.n == 6


def test_slow_loop_does_not_stretch_one_detection():
    """Vòng chậm + giãn lịch: kết quả YOLO không được dùng lại quá `max_age` (một lần nhận nhầm sẽ thành cảnh báo)."""
    yolo = Counter()
    an = Analyzer(None, None, None, yolo, Schedule(1, 1, 1, 3))
    an.governor.stride = 2
    prev, runs = {}, []
    for k in range(30):
        ts = 100 + k * 0.4
        f = _frame("main", k)
        f.ts = ts
        n = yolo.n
        prev = an.analyze(SyncedSet(ts, {"main": f, "side": None}, {}), k, prev)
        if yolo.n > n:
            runs.append(ts)
    assert max(b - a for a, b in zip(runs, runs[1:])) <= an.schedule.max_age + 0.4 + 1e-6
