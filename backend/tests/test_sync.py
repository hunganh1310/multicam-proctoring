import random

import cv2
import numpy as np
import pytest

from app.streaming.frames import Frame, RingBuffer, build_packet, parse_packet
from app.streaming.sync import FrameSynchronizer, estimate_offset


def fr(cam, seq, ts):
    return Frame(cam, seq, ts, ts, b"")


def test_packet_roundtrip():
    pkt = build_packet(7, 1_700_000_000.123, b"\xff\xd8jpeg", 640, 480)
    f = parse_packet("main", pkt, recv_ts=1_700_000_000.2)
    assert f.seq == 7 and abs(f.ts - 1_700_000_000.123) < 1e-6 and f.jpeg == b"\xff\xd8jpeg"
    assert (f.width, f.height) == (640, 480)


def test_packet_bad_clock_falls_back_to_recv():
    pkt = build_packet(1, 1000.0, b"x")
    f = parse_packet("main", pkt, recv_ts=2_000_000.0)
    assert f.ts == 2_000_000.0


def test_packet_late_frame_keeps_capture_time():
    """Khung kẹt trên mạng 8 s vẫn giữ đúng thời điểm chụp; khung "từ tương lai" thì không tin."""
    late = parse_packet("main", build_packet(1, 1_700_000_000.0, b"x"), recv_ts=1_700_000_008.0)
    assert late.ts == 1_700_000_000.0
    future = parse_packet("main", build_packet(1, 1_700_000_003.0, b"x"), recv_ts=1_700_000_000.0)
    assert future.ts == 1_700_000_000.0


def test_thumbnail_is_small_and_survives_bad_jpeg():
    img = np.random.default_rng(1).integers(0, 255, (384, 512, 3), np.uint8)
    f = Frame("main", 1, 0, 0, cv2.imencode(".jpg", cv2.GaussianBlur(img, (9, 9), 0))[1].tobytes())
    out = cv2.imdecode(np.frombuffer(f.thumbnail(), np.uint8), cv2.IMREAD_COLOR)
    assert out.shape == (192, 256, 3) and len(f.thumbnail()) < len(f.jpeg) / 3
    assert fr("main", 1, 0).thumbnail() == b""
    assert f._img is None and f.image is f.image                         # ảnh thu nhỏ không giữ ảnh giải mã
    f.release()
    assert f._img is None and f.image.shape == (384, 512, 3)


def test_ring_buffer_rates_drop_to_zero_when_camera_stops():
    rb = RingBuffer()
    for i in range(50):
        rb.push(Frame("main", i, 100 + i * 0.2, 100.5 + i * 0.2, b"x" * 1000))
    now = 100.5 + 49 * 0.2
    assert rb.fps(now) == pytest.approx(5, abs=0.4) and rb.delay(now) == pytest.approx(0.5)
    assert rb.kbps(now) == pytest.approx(40, abs=3)
    assert rb.fps(now + 5) == rb.kbps(now + 5) == 0 and rb.delay(now + 5) is None


def test_ring_buffer_window_and_order():
    rb = RingBuffer(seconds=1.0)
    for i in range(30):
        rb.push(fr("main", i, 100 + i * 0.1))
    assert len(rb) <= 11
    rb.push(fr("main", 99, rb.latest().ts - 0.05))  # đến trễ nhưng còn trong cửa sổ
    ts = [f.ts for f in rb.between(0, 1e9)]
    assert ts == sorted(ts)


def test_synchronizer_pairs_nearest_within_tolerance():
    bufs = {"main": RingBuffer(), "side": RingBuffer()}
    for i in range(10):
        bufs["main"].push(fr("main", i, 10 + i * 0.1))
        bufs["side"].push(fr("side", i, 10 + i * 0.1 + 0.03))
    s = FrameSynchronizer(bufs, tolerance_s=0.2)
    pair = s.latest()
    assert pair.frames["side"] is not None
    assert abs(pair.skew_ms["side"] - (-70)) < 1 or abs(pair.skew_ms["side"] - 30) < 1
    assert s.latest() is None  # không có khung mới
    s2 = FrameSynchronizer(bufs, tolerance_s=0.01)
    bufs["main"].push(fr("main", 50, 20.0))
    assert s2.latest().frames["side"] is None


def test_estimate_offset_prefers_low_rtt():
    # đồng hồ server nhanh hơn client 500 ms; một mẫu có RTT lớn bất đối xứng
    samples = [(0, 510, 20), (100, 610, 120), (200, 1000, 600), (300, 805, 310)]
    off, rtt = estimate_offset(samples)
    assert abs(off - 500) < 10 and rtt == 10


# ---------------------------------------------------------------- hai camera có độ trễ mạng khác nhau
P = 0.2


def play(main_delay, side_delay, jitter=0.0, side_stride=1, main_until=1e9, side_until=1e9, T=40.0):
    """Phát hai camera qua "mạng" có độ trễ riêng, gọi latest() mỗi P như vòng xử lý thật. Trả về [(now, SyncedSet)]."""
    rnd = random.Random(1)
    bufs = {"main": RingBuffer(), "side": RingBuffer()}
    s = FrameSynchronizer(bufs, tolerance_s=0.1)
    arrivals = []
    for cam, delay, stride, until in (("main", main_delay, 1, main_until), ("side", side_delay, side_stride, side_until)):
        t_prev = 0.0
        for k in range(0, int(T / P), stride):
            if k * P < until:
                t_prev = max(t_prev, 1000 + k * P + delay + rnd.random() * jitter)  # TCP giữ thứ tự
                arrivals.append((t_prev, cam, k))
    arrivals.sort()
    out, now = [], 1000.0
    while now < 1000 + T:
        while arrivals and arrivals[0][0] <= now:
            r, cam, k = arrivals.pop(0)
            bufs[cam].push(Frame(cam, k, 1000 + k * P, r, b""))
        x = s.latest(now)
        if x:
            out.append((now, x))
        now += P
    ts = [x.ts for _, x in out]
    assert ts == sorted(ts)
    return out


def both(out):
    return sum(1 for _, x in out if x.get("main") and x.get("side")) / len(out)


def exact(out):
    """Tỉ lệ bộ khung có đủ hai camera cùng mốc (không phải ghép lỏng)."""
    return sum(1 for _, x in out if x.get("main") and x.get("side") and abs(x.skew_ms["side"]) <= 100) / len(out)


@pytest.mark.parametrize("main_delay,side_delay,jitter", [
    (0.05, 0.05, 0.03), (0.05, 0.2, 0.05), (0.05, 0.35, 0.05), (0.05, 0.85, 0.1), (0.85, 0.05, 0.1), (0.05, 1.6, 0.05),
    (4.0, 0.05, 0.05), (0.05, 4.0, 0.05), (5.5, 0.05, 0.05),
])
def test_uneven_delay_keeps_both_views(main_delay, side_delay, jitter):
    out = play(main_delay, side_delay, jitter)
    start = 3 * max(main_delay, side_delay) + 2                         # lúc đầu chưa biết camera kia chậm bao nhiêu
    out = [(now, x) for now, x in out if now > 1000 + start]
    assert len(out) > 4.5 * (40 - start) and exact(out) > 0.95           # 5 Hz
    lag = [now - x.ts for now, x in out]
    assert max(lag) < max(main_delay, side_delay) + jitter + 2 * P + 0.01  # không chờ lâu hơn camera chậm


def test_heavy_jitter_still_mostly_paired():
    assert both(play(0.05, 0.05, jitter=0.6)) > 0.9


def test_beyond_wait_limit_falls_back_to_loose_pairs():
    out = play(0.05, 6.6)
    x = out[-1][1]
    assert both(out[60:]) > 0.9 and -1000 <= x.skew_ms["side"] < -100


def test_side_at_half_rate_does_not_lose_pairs():
    out = play(0.05, 0.05, side_stride=2)
    assert sum(1 for _, x in out if x.get("side")) >= 95                 # mọi khung camera phụ đều được ghép


@pytest.mark.parametrize("dead", ["main", "side"])
def test_one_camera_dead_other_still_analyzed(dead):
    out = play(0.05, 0.05, **{f"{dead}_until": 10.0})
    alive = "side" if dead == "main" else "main"
    after = [(now, x) for now, x in out if now > 1013]
    assert len(after) > 120 and all(x.get(alive) and x.get(dead) is None for _, x in after)
    assert all(now - x.ts < 0.5 for now, x in after)                     # hết 2 s thì thôi chờ camera đã chết


def test_cameras_dropping_different_marks_are_still_paired():
    """Khi nghẽn, mỗi camera bỏ các mốc khác nhau: ghép với khung lệch một hai mốc thay vì coi như không thấy."""
    rnd = random.Random(3)
    bufs = {"main": RingBuffer(), "side": RingBuffer()}
    s = FrameSynchronizer(bufs, tolerance_s=0.1)
    out, now = [], 1000.0
    for k in range(200):
        now = 1000 + k * P + 0.05
        for cam in bufs:
            if rnd.random() < 0.5:
                bufs[cam].push(Frame(cam, k, 1000 + k * P, now, b""))
        x = s.latest(now)
        if x:
            out.append((now, x))
    assert both(out) > 0.85 and exact(out) < 0.7


def test_single_camera_never_waits():
    out = play(0.05, 0.05, side_until=0.0)
    assert len(out) > 190 and all(now - x.ts < 0.3 for now, x in out)
