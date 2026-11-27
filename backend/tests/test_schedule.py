"""Lịch chạy theo tần suất: mỗi module chạy đúng một lần sau mỗi `every` vòng."""
import numpy as np

from app.cv.analyzer import Analyzer, Schedule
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
    assert face.n == 60 and hands.n == 60 and pose.n == 30
    assert yolo.n == 20  # 2 camera x 10 lần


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
