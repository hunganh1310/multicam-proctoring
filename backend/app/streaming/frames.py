"""Khung hình có gắn timestamp và ring buffer theo thời gian cho từng camera."""
from __future__ import annotations

import bisect
import struct
import threading
import time
from collections import deque
from dataclasses import dataclass, field

import cv2
import numpy as np

# Header nhị phân của mỗi gói khung hình gửi qua WebSocket:
#   magic 'FRM1' (4B) | seq uint32 (4B) | capture_ts float64 ms, theo đồng hồ server (8B)
#   | width uint16 | height uint16  -> tổng 20 byte, phần còn lại là JPEG.
HEADER = struct.Struct("<4sIdHH")
MAGIC = b"FRM1"


@dataclass
class Frame:
    camera: str
    seq: int
    ts: float          # thời điểm chụp (giây, đồng hồ server sau khi bù lệch)
    recv_ts: float     # thời điểm server nhận
    jpeg: bytes
    width: int = 0
    height: int = 0
    _img: np.ndarray | None = field(default=None, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def image(self) -> np.ndarray:
        """Giải mã JPEG một lần, dùng lại cho mọi module."""
        with self._lock:
            if self._img is None:
                arr = np.frombuffer(self.jpeg, dtype=np.uint8)
                img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                if img is None:
                    raise ValueError("JPEG không hợp lệ")
                self._img = img
                self.height, self.width = img.shape[:2]
            return self._img


def parse_packet(camera: str, data: bytes, recv_ts: float | None = None) -> Frame:
    if len(data) < HEADER.size:
        raise ValueError("gói quá ngắn")
    magic, seq, ts_ms, w, h = HEADER.unpack_from(data)
    if magic != MAGIC:
        raise ValueError("sai magic")
    recv = recv_ts if recv_ts is not None else time.time()
    ts = ts_ms / 1000.0 if ts_ms > 0 else recv
    # Bảo vệ: timestamp lệch quá xa (client chưa đồng bộ đồng hồ) -> dùng thời điểm nhận.
    if abs(ts - recv) > 5.0:
        ts = recv
    return Frame(camera, seq, ts, recv, bytes(data[HEADER.size:]), w, h)


def build_packet(seq: int, ts: float, jpeg: bytes, w: int = 0, h: int = 0) -> bytes:
    return HEADER.pack(MAGIC, seq, ts * 1000.0, w, h) + jpeg


class RingBuffer:
    """Lưu các khung hình trong `seconds` giây gần nhất, sắp theo timestamp."""

    def __init__(self, seconds: float = 12.0) -> None:
        self.seconds = seconds
        self._frames: deque[Frame] = deque()
        self._lock = threading.Lock()
        self.total = 0
        self.dropped_out_of_order = 0

    def push(self, f: Frame) -> None:
        with self._lock:
            if self._frames and f.ts < self._frames[-1].ts:
                # Khung đến trễ (mạng xáo trộn) – chèn đúng vị trí nếu còn trong cửa sổ.
                if f.ts < self._frames[0].ts:
                    self.dropped_out_of_order += 1
                    return
                ts_list = [x.ts for x in self._frames]
                idx = bisect.bisect_right(ts_list, f.ts)
                self._frames.insert(idx, f)
            else:
                self._frames.append(f)
            self.total += 1
            cutoff = self._frames[-1].ts - self.seconds
            while self._frames and self._frames[0].ts < cutoff:
                self._frames.popleft()

    def latest(self) -> Frame | None:
        with self._lock:
            return self._frames[-1] if self._frames else None

    def nearest(self, ts: float, tolerance: float) -> Frame | None:
        with self._lock:
            if not self._frames:
                return None
            ts_list = [x.ts for x in self._frames]
        i = bisect.bisect_left(ts_list, ts)
        best: Frame | None = None
        best_d = tolerance
        for j in (i - 1, i):
            if 0 <= j < len(ts_list):
                d = abs(ts_list[j] - ts)
                if d <= best_d:
                    best_d, best = d, self._frames[j]
        return best

    def between(self, t0: float, t1: float) -> list[Frame]:
        with self._lock:
            return [f for f in self._frames if t0 <= f.ts <= t1]

    def fps(self, window: float = 3.0) -> float:
        with self._lock:
            if len(self._frames) < 2:
                return 0.0
            t_end = self._frames[-1].ts
            n = sum(1 for f in self._frames if f.ts >= t_end - window)
        return n / window

    def __len__(self) -> int:
        return len(self._frames)
