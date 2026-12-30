"""Đồng bộ thời gian giữa nhiều luồng camera.

Mỗi client tự ước lượng độ lệch đồng hồ với server bằng giao thức ping/pong kiểu NTP
(xem `frontend/src/lib/clock.ts`) và gắn timestamp *đã quy về đồng hồ server* vào
từng khung hình. Server ghép khung hình giữa các camera theo timestamp gần nhất trong
một ngưỡng dung sai, chờ camera tới chậm trong giới hạn cho phép.
"""
from __future__ import annotations

import statistics
import time
from dataclasses import dataclass

from .frames import Frame, RingBuffer

MAIN = "main"
SIDE = "side"
CAMERAS = (MAIN, SIDE)


@dataclass
class SyncedSet:
    ts: float                         # timestamp tham chiếu (khung camera chính; mất webcam thì là camera phụ)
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
    """Chọn bộ khung kế tiếp để phân tích từ các camera có độ trễ mạng khác nhau.

    1. Mốc mới nhất mà MỌI camera đều đã có khung (lệch ≤ `tolerance_s`): dùng ngay.
    2. Chưa có: khung của camera tới nhanh được giữ lại chờ camera tới chậm. Mức chờ theo chênh lệch độ trễ đo được,
       trong [`wait_s`, `max_wait_s`]. Không chờ camera đã im lặng quá `stale_s`, chưa từng nối, hoặc đã gửi khung
       mới hơn mốc đó (TCP giữ thứ tự nên khung của mốc đó đã bị bỏ ở phía gửi).
    3. Hết chờ: phân tích khung đang có. Camera kia được ghép lỏng bằng khung gần nhất lệch ≤ `REUSE_S` (hai camera bỏ
       các mốc khác nhau khi nghẽn; có thể dùng lại khung vừa dùng), hoặc khung chưa dùng cũ hơn ≤ `LOOSE_S`, nếu không
       có thì là None (không biết). Không có khung webcam thì lấy camera phụ làm mốc để vẫn giám sát được.

    `max_wait_s` phải đủ lớn: camera trễ hơn camera kia quá `max_wait_s + LOOSE_S` thì không bao giờ được ghép.
    """

    LOOSE_S = 1.0
    REUSE_S = 0.4
    WAIT_MARGIN_S = 0.2

    def __init__(self, buffers: dict[str, RingBuffer], tolerance_s: float, ref: str = MAIN, *,
                 wait_s: float = 0.5, max_wait_s: float = 6.0, stale_s: float = 2.0) -> None:
        self.buffers = buffers
        self.tolerance = tolerance_s
        self.ref = ref
        self.wait_s, self.max_wait_s, self.stale_s = wait_s, max_wait_s, stale_s
        self._last_ts = float("-inf")                                     # mốc của bộ khung gần nhất đã trả về
        self._used: dict[str, float] = {c: float("-inf") for c in buffers}  # khung mới nhất đã dùng của mỗi camera
        self.skews: dict[str, list[float]] = {c: [] for c in buffers}

    def latest(self, now: float | None = None) -> SyncedSet | None:
        """Bộ khung kế tiếp; None nếu chưa có gì mới hoặc còn đang chờ camera tới chậm."""
        now = time.time() if now is None else now
        floor = self._last_ts - self.tolerance
        fresh = {c: b.after(max(floor, self._used[c])) for c, b in self.buffers.items()}
        for f in reversed(fresh.get(self.ref, [])):
            frames = {c: f if c == self.ref else b.nearest(f.ts, self.tolerance) for c, b in self.buffers.items()}
            if all(frames.values()):
                return self._take(f, frames)
        for anchor in sorted(self.buffers, key=lambda c: c != self.ref):  # webcam trước
            for f in reversed(fresh[anchor]):
                frames = {c: f if c == anchor else b.nearest(f.ts, self.tolerance) for c, b in self.buffers.items()}
                missing = [c for c, g in frames.items() if g is None]
                if any(self._may_arrive(f, c, now) for c in missing):
                    continue
                for c in missing:
                    late = [g for g in self.buffers[c].after(max(self._used[c], f.ts - self.LOOSE_S)) if g.ts <= f.ts]
                    frames[c] = self.buffers[c].nearest(f.ts, self.REUSE_S) or (late[-1] if late else None)
                return self._take(f, frames)
        return None

    def _may_arrive(self, f: Frame, cam: str, now: float) -> bool:
        """Còn đáng chờ khung cùng mốc với `f` của camera `cam` không."""
        g = self.buffers[cam].latest()
        if g is None or g.ts > f.ts + self.tolerance or now - g.recv_ts > self.stale_s:
            return False
        behind = (g.recv_ts - g.ts) - (f.recv_ts - f.ts)
        limit = min(self.max_wait_s, max(self.wait_s, behind + self.WAIT_MARGIN_S))
        return now - f.recv_ts < limit

    def _take(self, anchor: Frame, frames: dict[str, Frame | None]) -> SyncedSet:
        skew: dict[str, float] = {}
        for cam, f in frames.items():
            if f is None:
                continue
            self._used[cam] = max(self._used[cam], f.ts)
            skew[cam] = (f.ts - anchor.ts) * 1000.0
            if cam != self.ref and frames.get(self.ref) is not None:
                hist = self.skews[cam]
                hist.append((f.ts - frames[self.ref].ts) * 1000.0)
                if len(hist) > 500:
                    del hist[:250]
        self._last_ts = max(self._last_ts, anchor.ts)  # mốc trả về không bao giờ lùi
        return SyncedSet(self._last_ts, frames, skew)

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
