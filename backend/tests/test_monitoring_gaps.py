"""Gói vẫn tới mà không giám sát được gì (ảnh hỏng, giờ chụp đứng yên) phải bị coi là mất camera (thời gian giả)."""
import cv2
import numpy as np
import pytest

from app.config import get_settings
from app.cv.analyzer import Analyzer
from app.cv.types import ObjDet
from app.evidence.recorder import EvidenceRecorder
from app.streaming.frames import Frame, RingBuffer
from app.streaming.processor import AttemptProcessor

T0 = 1_800_000_000.0
GOOD = cv2.imencode(".jpg", np.full((48, 64, 3), 90, np.uint8))[1].tobytes()
BAD = b"\xff\xd8 rac"


class Objects:
    """Luôn thấy một người cầm điện thoại."""

    def detect(self, img):
        return [ObjDet("person", 0.9, (1, 1, 40, 40)), ObjDet("phone", 0.9, (1, 1, 9, 9))]


class Rig:
    def __init__(self):
        self.alerts, self.now = [], T0
        self.p = AttemptProcessor(990, get_settings(), Analyzer(objects=Objects()), require_side=True,
                                  persist_alert=self.persist)
        self.p.connected = {"main": True, "side": True}
        self.p.active = True
        self.p._active_since = self.p.devices.created_at = self.p.devices._main_since = self.p._last_check = T0

    def persist(self, a, snap):
        self.alerts.append((a.type, a.cameras, a.details.get("reason"), snap))
        return len(self.alerts)

    def run(self, seconds, main=GOOD, side=GOOD, ts=lambda now: now):
        for _ in range(round(seconds * 5)):
            self.now += 0.2
            for cam, jpeg in (("main", main), ("side", side)):
                if jpeg is not None:
                    self.p.push_frame(Frame(cam, 0, ts(self.now), self.now, jpeg))
            self.p.devices.seen("mic", self.now)
            self.p.step(self.now)
            self.p.check_devices(self.now)
        return self

    def types(self):
        return [a[0] for a in self.alerts]


@pytest.fixture
def rig(monkeypatch):
    monkeypatch.setattr(EvidenceRecorder, "schedule_clip", lambda *a, **k: None)
    r = Rig()
    yield r
    r.p.stop()


def test_good_frames_raise_only_the_phone_alert(rig):
    rig.run(20)
    assert "CAMERA_LOST" not in rig.types() and "PHONE" in rig.types() and not rig.p.pause.paused


@pytest.mark.parametrize("bad,pause", [("side", "CAMERA_SIDE_LOST"), ("main", "CAMERA_MAIN_LOST")])
def test_broken_images_on_one_camera(rig, bad, pause):
    """Từng tắt nhận diện của cả hai camera mà không có cảnh báo nào."""
    good = "side" if bad == "main" else "main"
    rig.run(10, **{bad: BAD})
    phone = next(a for a in rig.alerts if a[0] == "PHONE")
    assert phone[1] == [good] and phone[3]                               # camera kia vẫn phát hiện, vẫn có ảnh
    assert [a[1:3] for a in rig.alerts if a[0] == "CAMERA_LOST"] == [([bad], "bad_image")]
    assert not rig.p.pause.paused
    rig.run(8, **{bad: BAD})
    assert rig.p.pause.reasons == (pause,)
    rig.run(1)
    assert rig.p.devices.has_signal(bad, rig.now)                        # ảnh tốt trở lại thì camera được tính là có tín hiệu


def test_one_broken_image_is_harmless(rig):
    rig.run(3).run(0.2, side=BAD).run(10)
    assert "CAMERA_LOST" not in rig.types() and not rig.p.pause.paused


@pytest.mark.parametrize("ts", [lambda now: T0 + 1, lambda now: T0 + 1 + (now - T0) / 1000], ids=["dung-yen", "nhich-1ms"])
def test_frozen_capture_time_counts_as_lost(rig, ts):
    """Giờ chụp không tiến: server không có khung mới để phân tích, từng im lặng suốt 30 s."""
    rig.run(1).run(18, ts=ts)
    assert {a[1][0] for a in rig.alerts if a[0] == "CAMERA_LOST"} == {"main", "side"}
    assert rig.p.pause.reasons == ("CAMERA_MAIN_LOST", "CAMERA_SIDE_LOST")


def test_late_burst_after_congestion_is_still_a_signal(rig):
    rig.run(3)
    queued = [rig.now + 0.2 * k for k in range(1, 16)]
    rig.now += 3
    for t in queued:                                                     # nghẽn 3 s rồi các khung tới dồn một lúc
        for cam in ("main", "side"):
            rig.p.push_frame(Frame(cam, 0, t, rig.now, GOOD))
    rig.run(10)
    assert "CAMERA_LOST" not in rig.types() and not rig.p.pause.paused


def test_clip_survives_broken_images(tmp_path):
    bufs = {"main": RingBuffer(), "side": RingBuffer()}
    for k in range(10):
        for cam, jpeg in (("main", GOOD), ("side", BAD)):
            bufs[cam].push(Frame(cam, k, 100 + k * 0.2, 100 + k * 0.2, jpeg))
    rel = EvidenceRecorder(tmp_path, 1, 1, 1, 5).write_clip("c", bufs, 100, 101.8)
    assert len(list((tmp_path / rel).glob("*.jpg"))) >= 9
