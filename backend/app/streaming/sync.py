"""Đồng bộ thời gian giữa nhiều luồng camera.

Mỗi client tự ước lượng độ lệch đồng hồ với server bằng giao thức ping/pong kiểu NTP
(xem `frontend/src/lib/clock.ts`) và gắn timestamp *đã quy về đồng hồ server* vào
từng khung hình. Server ghép khung hình giữa các camera theo timestamp gần nhất trong
một ngưỡng dung sai.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass

from .frames import Frame, RingBuffer

MAIN = "main"
SIDE = "side"
CAMERAS = (MAIN, SIDE)


@dataclass
class SyncedSet:
    ts: float                         # timestamp tham chiếu (khung camera chính)
    frames: dict[str, Frame | None]   # camera -> khung (None nếu không ghép được)
    skew_ms: dict[str, float]         # độ lệch so với tham chiếu

    def get(self, cam: str) -> Frame | None:
        return self.frames.get(cam)


def estimate_offset(samples: list[tuple[float, float, float]]) -> tuple[float, float]:
    """Ước lượng lệch đồng hồ từ các mẫu (t0_client, t_server, t1_client).

    offset = t_server - (t0 + t1)/2 ; chọn mẫu có RTT nhỏ nhất (ít nhiễu nhất)
    rồi lấy trung vị của nửa tốt nhất. Trả về (offset, rtt_min).
    """
    if not samples:
        return 0.0, 0.0
    scored = sorted(((t1 - t0, ts - (t0 + t1) / 2) for t0, ts, t1 in samples))
    best = scored[: max(1, len(scored) // 2)]
    return statistics.median(o for _, o in best), scored[0][0]


class FrameSynchronizer:
    """Ghép khung hình mới nhất của camera tham chiếu với khung gần nhất của các camera khác."""

    def __init__(self, buffers: dict[str, RingBuffer], tolerance_s: float, ref: str = MAIN) -> None:
        self.buffers = buffers
        self.tolerance = tolerance_s
        self.ref = ref
        self._last_ref_seq: int | None = None
        self.skews: dict[str, list[float]] = {c: [] for c in buffers}

    def latest(self, require_new: bool = True) -> SyncedSet | None:
        ref_buf = self.buffers.get(self.ref)
        ref = ref_buf.latest() if ref_buf else None
        if ref is None:
            # Không có camera chính: dùng camera bất kỳ còn khung để vẫn giám sát được.
            for cam, buf in self.buffers.items():
                f = buf.latest()
                if f is not None:
                    return SyncedSet(f.ts, {c: (f if c == cam else None) for c in self.buffers}, {})
            return None
        if require_new and ref.seq == self._last_ref_seq:
            return None
        self._last_ref_seq = ref.seq
        frames: dict[str, Frame | None] = {self.ref: ref}
        skew: dict[str, float] = {self.ref: 0.0}
        for cam, buf in self.buffers.items():
            if cam == self.ref:
                continue
            f = buf.nearest(ref.ts, self.tolerance)
            frames[cam] = f
            if f is not None:
                s = (f.ts - ref.ts) * 1000.0
                skew[cam] = s
                hist = self.skews[cam]
                hist.append(s)
                if len(hist) > 500:
                    del hist[:250]
        return SyncedSet(ref.ts, frames, skew)

    def at(self, ts: float) -> SyncedSet:
        """Ghép khung hình tại thời điểm bất kỳ (dùng khi phát lại offline)."""
        frames = {c: b.nearest(ts, self.tolerance) for c, b in self.buffers.items()}
        skew = {c: (f.ts - ts) * 1000.0 for c, f in frames.items() if f is not None}
        return SyncedSet(ts, frames, skew)

    def skew_stats(self) -> dict[str, dict[str, float]]:
        out = {}
        for cam, h in self.skews.items():
            if h:
                ab = [abs(x) for x in h]
                recent = ab[-100:]  # trung vị trên ~20 s gần nhất (5 Hz) để phản ánh tình trạng hiện tại
                out[cam] = {"mean_abs_ms": statistics.fmean(ab), "max_abs_ms": max(ab), "n": len(h),
                            "median_abs_ms": round(statistics.median(recent), 1)}
        return out
