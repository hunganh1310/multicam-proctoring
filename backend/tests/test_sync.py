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
