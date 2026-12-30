"""Test tạm dừng bài thi: trạng thái dừng, theo dõi mất thiết bị, ghép trong AttemptProcessor (thời gian giả)."""
from types import SimpleNamespace

import numpy as np
import pytest
from sqlalchemy import create_engine, text

from app.audio.buffer import AudioChunk
from app.config import get_settings
from app.db import migrate
from app.models import Attempt
from app.risk.engine import Alert
from app.streaming.devices import DeviceWatch
from app.streaming.frames import Frame
from app.streaming.pause import PRIORITY, PauseState
from app.streaming.processor import AttemptProcessor
from app.streaming.sync import SyncedSet

T0 = 1_800_000_000.0


# ---------------------------------------------------------------- PauseState
def test_noise_limit_counts_only_noise_pauses():
    st = PauseState()
    for reason in ("PROCTOR", "MIC_LOST", "CAMERA_SIDE_LOST", "LOUD_NOISE", "LOUD_NOISE", "LOUD_NOISE"):
        assert st.add(reason, 0.0)
        assert st.manual is (reason != "LOUD_NOISE")
        assert st.clear(1.0)
    assert (st.count, st.noise_count, st.total_s) == (6, 3, 6.0)
    assert st.add("LOUD_NOISE", 0.0) and st.manual          # lần ồn thứ 4


def test_reasons_accumulate_without_new_pause():
    st = PauseState()
    assert st.add("LOUD_NOISE", 10.0) and not st.manual
    assert st.add("MIC_LOST", 12.0)                          # thủ công ghi đè ồn
    assert st.add("CAMERA_SIDE_LOST", 13.0)
    assert (st.reasons, st.reason) == (("CAMERA_SIDE_LOST", "MIC_LOST"), "CAMERA_SIDE_LOST")
    assert (st.count, st.noise_count, st.paused_at, st.manual) == (1, 1, 10.0, True)
    assert not st.add("MIC_LOST", 14.0) and not st.add("LOUD_NOISE", 14.0)   # không có gì đổi
    assert not st.proctor_pause(15.0)                        # đang dừng thủ công sẵn
    assert st.clear(20.0) and (st.total_s, st.reasons, st.reason) == (10.0, (), None)


def test_messages_tell_what_to_do():
    seen = set()
    for r in PRIORITY:
        m = PauseState(0.0, 0.0, 1, 1, (r,)).message()
        assert m["reason"] == r and m["reasons"] == [r] and "Đồng hồ làm bài đang dừng" in m["message"]
        assert ("chờ giám thị" in m["message"]) is m["manual_resume"] is (r != "LOUD_NOISE")
        assert "gian lận" not in m["message"].lower()
        seen.add(m["message"])
    assert len(seen) == len(PRIORITY)


def test_state_roundtrip_and_legacy_row():
    a = Attempt()
    PauseState(T0, 3.0, 5, 2, ("CAMERA_SIDE_LOST", "MIC_LOST")).save_to(a)
    assert PauseState.from_attempt(a) == PauseState(T0, 3.0, 5, 2, ("CAMERA_SIDE_LOST",))
    a.pause_reason = None                                    # dữ liệu cũ
    assert PauseState.from_attempt(a).reasons == ("LOUD_NOISE",)


def test_migrate_backfills_noise_count(tmp_path):
    """Trước đây chỉ có dừng vì ồn: lượt đang dừng lần 4 vẫn phải chờ giám thị sau khi nâng cấp."""
    eng = create_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE attempts (id INTEGER PRIMARY KEY, pause_count INTEGER)"))
        c.execute(text("INSERT INTO attempts VALUES (1, 4), (2, NULL)"))
    migrate(eng)
    with eng.begin() as c:
        c.execute(text("UPDATE attempts SET pause_count = 9"))
    migrate(eng)                                             # chạy lại không ghi đè
    with eng.begin() as c:
        assert [r[0] for r in c.execute(text("SELECT noise_pause_count FROM attempts ORDER BY id"))] == [4, 0]


# ---------------------------------------------------------------- DeviceWatch
def watch(require_side=True, seen=("main", "side", "mic")):
    w = DeviceWatch(require_side, 5.0, 2.0, T0)
    for d in seen:
        w.seen(d, T0)
    return w


def test_loss_under_limit_is_ignored():
    w = watch()
    assert w.lost(T0 + 4.9, T0) == []
    w.seen("main", T0 + 4.9)
    w.seen("side", T0 + 4.9)
    w.seen("mic", T0 + 4.9)
    assert w.lost(T0 + 9.8, T0) == []


def test_main_lost_does_not_blame_mic():
    w = watch(require_side=False)
    assert w.lost(T0 + 5.1, T0) == ["CAMERA_MAIN_LOST"]
    w.seen("main", T0 + 20)                                  # có hình lại: micro được ân hạn từ lúc này
    assert w.lost(T0 + 20.1, T0) == []
    for i in range(6):
        w.seen("main", T0 + 21 + i)
    assert w.lost(T0 + 26, T0) == ["MIC_LOST"]


def test_side_only_when_required():
    for required, expect in ((True, ["CAMERA_SIDE_LOST"]), (False, [])):
        w = watch(required)
        w.seen("main", T0 + 6)
        w.seen("mic", T0 + 6)
        assert w.lost(T0 + 6, T0) == expect


def test_grace_from_start_and_mic_never_seen():
    w = watch(require_side=False, seen=())
    assert w.lost(T0 + 100, T0 + 96) == []                   # vừa bấm bắt đầu 4 s
    w.seen("main", T0 + 101)
    assert w.lost(T0 + 101.2, T0 + 96) == []                 # webcam vừa có hình
    for i in range(6):
        w.seen("main", T0 + 102 + i)
    assert w.lost(T0 + 107, T0 + 96) == ["MIC_LOST"]         # chưa từng có gói âm thanh nào


def test_signals():
    w = watch(require_side=False, seen=("main", "mic"))
    assert w.signals(T0 + 1) == {"main": True, "side": None, "mic": True}
    w.seen("side", T0 + 1)
    assert w.signals(T0 + 2.5) == {"main": False, "side": True, "mic": False}
    w.seen("main", T0 + 3)
    w.seen("mic", T0 + 3)
    w.dropped("main", T0 + 3)                                # WS đóng: báo mất ngay, cả micro
    assert w.signals(T0 + 3) == {"main": False, "side": True, "mic": False}
    assert watch(seen=()).signals(T0)["side"] is False


def test_network_loss_gets_longer_grace_than_device_fault():
    def lost_after(prepare=lambda w: None, dev="main"):
        w = DeviceWatch(True, 5.0, 2.0, T0, net_lost_s=15.0)
        for d in ("main", "side", "mic"):
            w.seen(d, T0)
        prepare(w)
        for t in range(1, 40):
            for d in {"main", "side", "mic"} - {dev} - ({"mic"} if dev == "main" else set()):
                w.seen(d, T0 + t)
            if w.lost(T0 + t, T0):
                return t
    assert lost_after() == 16                                            # im lặng: coi là rớt mạng
    assert lost_after(lambda w: w.dropped("main", T0)) == 16             # WS đứt không có gói đóng
    assert lost_after(lambda w: w.dropped("main", T0, clean=True)) == 6  # rời trang
    assert lost_after(lambda w: w.fault("side", T0), "side") == 6        # camera bị rút
    assert lost_after(dev="mic") == 6                                    # webcam còn hình: không phải do mạng
    w = DeviceWatch(False, 5.0, 2.0, T0, net_lost_s=15.0)
    w.fault("main", T0)
    w.seen("main", T0 + 3)                                               # có hình lại thì xoá lỗi thiết bị
    assert w.lost(T0 + 10, T0) == []
    w.dropped("main", T0 + 12, clean=True)                               # nghẽn 9 s rồi mới tải lại trang
    assert w.lost(T0 + 16, T0) == [] and w.lost(T0 + 17.5, T0) == ["CAMERA_MAIN_LOST"]


# ---------------------------------------------------------------- ghép trong AttemptProcessor
@pytest.fixture
def rig(monkeypatch):
    """Bộ xử lý không chạy luồng nền; `rig.at(t, devices)` gửi gói mỗi 1 s tới T0 + t rồi kiểm tra thiết bị."""
    class Rig:
        def __init__(self, net_lost_s=5.0):
            self.now, self.notes, self.emitted, self.saved = T0, [], [], []
            # chỉ thay đồng hồ trong processor, không đụng module time chung
            monkeypatch.setattr("app.streaming.processor.time", SimpleNamespace(time=lambda: self.now))
            s = get_settings().model_copy(update={"network_lost_pause_s": net_lost_s})
            self.p = AttemptProcessor(515151, s, None, require_side=True, notify_candidate=self.notes.append,
                                      emit=self.emitted.append, persist_pause=self.saved.append)
            self.p.active = True

        def at(self, t, *devices):
            while self.now < T0 + t:
                self.now += 1.0
                for d in devices:
                    if d == "mic":
                        self.p.push_audio(AudioChunk(0, self.now, self.now, np.zeros(1600, np.int16), 8000))
                    else:
                        self.p.push_frame(Frame(d, 0, self.now, self.now, b""))
                self.p.check_devices(self.now)

        def types(self):
            return [(m["type"], m.get("reason") or m.get("by")) for m in self.notes]

    r = Rig()
    r.make = Rig
    yield r
    r.p.stop()


ALL = ("main", "side", "mic")


def test_processor_side_lost_resume_then_lost_again(rig):
    rig.at(10, *ALL)
    rig.at(15, "main", "mic")
    assert not rig.p.pause.paused
    rig.at(16, "main", "mic")
    assert rig.types() == [("pause", "CAMERA_SIDE_LOST")] and rig.saved[-1].reason == "CAMERA_SIDE_LOST"
    rig.at(30, *ALL)                                         # nối lại KHÔNG tự mở bài thi
    assert rig.p.pause.paused and rig.p.status()["devices"] == {"main": True, "side": True, "mic": True}
    rig.at(40, "main", "mic")
    assert rig.p.status()["devices"]["side"] is False
    assert rig.p.proctor_resume() is True                    # cho tiếp tục dù camera phụ vẫn mất
    rig.at(100, "main", "mic")
    assert not rig.p.pause.paused and rig.types()[-1] == ("resume", "proctor")
    rig.at(101, *ALL)                                        # có tín hiệu lại rồi mất lần nữa
    rig.at(106, "main", "mic")
    assert not rig.p.pause.paused
    rig.at(107, "main", "mic")
    assert rig.p.pause.reasons == ("CAMERA_SIDE_LOST",) and rig.p.pause.count == 2
    assert rig.p.pause.total_s == 24.0                       # lần đầu dừng từ giây 16 tới 40


def test_processor_several_reasons_one_pause(rig):
    rig.at(5, *ALL)
    rig.at(11, "main", "mic")                                # mất camera phụ
    rig.at(17, "main")                                       # rồi mất tiếng
    assert rig.p.pause.count == 1 and rig.p.pause.paused_at == T0 + 11
    m = rig.notes[-1]
    assert m["type"] == "pause" and m["reasons"] == ["CAMERA_SIDE_LOST", "MIC_LOST"] and "micro" in m["message"]
    st = rig.p.status()
    assert (st["pause_reason"], st["pause_reasons"], st["pause_manual"]) == ("CAMERA_SIDE_LOST", ["CAMERA_SIDE_LOST", "MIC_LOST"], True)
    assert [x["type"] for x in rig.emitted if x["type"] == "pause"] == ["pause", "pause"]
    n = len(rig.notes)
    rig.at(60, "main")
    assert len(rig.notes) == n                               # không phát lặp khi không có gì đổi


def test_processor_quiet_does_not_reopen_manual_pause(rig):
    """Đang dừng vì ồn mà giám thị bấm tạm dừng: yên lặng bao lâu cũng không tự mở."""
    rig.at(5, *ALL)
    with rig.p._audio_lock:
        rig.p.pause.add("LOUD_NOISE", rig.now)
    assert rig.p.proctor_pause() is True and rig.p.proctor_pause() is False
    for _ in range(20):
        rig.at(rig.now - T0 + 1, *ALL)
        rig.p.process_audio(rig.now)
    assert rig.p.pause.reasons == ("PROCTOR",) and rig.p.pause.count == 1


def test_processor_inactive_or_stopped_never_pauses(rig):
    rig.p.active = False                                     # đang kiểm tra thiết bị, chưa làm bài
    rig.at(60)
    assert not rig.p.pause.paused
    rig.p.active = True                                      # bấm bắt đầu -> ân hạn tính lại
    rig.at(64)
    assert not rig.p.pause.paused
    rig.p.stop()
    rig.at(90)
    assert not rig.p.pause.paused and rig.p.proctor_pause() is False and rig.notes == []


def test_processor_camera_lost_event_needs_long_silence(rig):
    """Mạng chập chờn vài giây không sinh sự kiện; im lặng quá 5 s thì ghi đúng một lần mỗi lần mất."""
    r = rig.make(net_lost_s=600.0)
    seen = []
    r.p.persist_alert = lambda a, snap: seen.append(a.type) or len(seen)

    def go(t, *devices):
        while r.now < T0 + t:
            r.at(r.now - T0 + 1, *devices)
            r.p._check_lost(r.now)
            r.p.process_audio(r.now)
    go(10, *ALL)
    r.p.set_connected("main", False)
    go(14, "side")
    r.p.set_connected("main", True)
    go(20, *ALL)
    assert seen == []
    go(40, "side")
    assert seen == ["CAMERA_LOST"]                                        # rớt cả mic: không báo thêm MIC_LOST
    go(50, *ALL)
    go(60, "side")
    assert seen == ["CAMERA_LOST"] * 2
    r.p.stop()


# ---------------------------------------------------------------- mạng chập chờn
def _camera_lost(rig):
    return [m for m in rig.emitted if m["type"] == "alert" and m["event_type"] == "CAMERA_LOST"]


@pytest.mark.parametrize("gap,n", [(1.0, 0), (4.8, 1)])
def test_repeated_short_dropouts_leave_a_trace(rig, gap, n):
    """Ngắt 4,8 s rồi lại nối thì không lần nào đủ 5 s, nhưng cộng lại quá nửa thời gian không nhìn thấy."""
    last = T0
    for k in range(1, 451):                                                # 90 s, mỗi vòng 0,2 s
        rig.now = T0 + k * 0.2
        rig.p.devices.seen("side", rig.now)
        if rig.now - last >= gap - 1e-6 or k == 1:
            rig.p.devices.seen("main", rig.now)
            last = rig.now
        rig.p._check_lost(rig.now)
    assert len(_camera_lost(rig)) == n


def test_alert_snapshot_uses_analyzed_frames(rig):
    """Camera phụ được ghép lỏng: ảnh bằng chứng phải có đủ hai góc như lúc phân tích."""
    got = []
    rig.p.evidence = SimpleNamespace(snapshot=lambda name, frames, *a: got.append(frames),
                                     schedule_clip=lambda *a, **k: None)
    main, side = Frame("main", 1, T0, T0, b"m"), Frame("side", 1, T0 - 0.8, T0, b"s")
    rig.p.step(T0 + 0.1, SyncedSet(T0, {"main": main, "side": side}, {}))
    rig.p._on_alert(Alert("PHONE", "high", T0 - 2, T0, tier="multi"))
    assert got == [{"main": main, "side": side}]


def test_camera_too_late_to_pair_is_reported_once(rig):
    """Webcam vẫn gửi nhưng hình trễ quá giới hạn chờ ghép: không được im lặng bỏ qua."""
    for k in range(1, 151):                                                # 30 s
        rig.now = T0 + k * 0.2
        rig.p.devices.seen("main", rig.now)
        rig.p.devices.seen("side", rig.now)
        side = Frame("side", k, rig.now, rig.now, b"")
        rig.p.step(rig.now, SyncedSet(rig.now, {"main": None, "side": side}, {}))
    assert [m["cameras"] for m in _camera_lost(rig)] == [["main"]]
