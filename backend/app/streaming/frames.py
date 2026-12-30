"""Khung hình có gắn timestamp và ring buffer theo thời gian cho từng camera."""
from __future__ import annotations

import bisect
import statistics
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
# Timestamp của client chỉ bị thay bằng thời điểm nhận khi vô lý: ở tương lai, hoặc cũ hơn mọi độ trễ mạng có thể có.
# Khung tới trễ vài giây do mạng nghẽn PHẢI giữ đúng thời điểm chụp, nếu không hai camera sẽ bị ghép sai.
MAX_FUTURE_S = 1.0
MAX_LATE_S = 30.0
THUMB_WIDTH = 256
THUMB_QUALITY = 50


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
    _thumb: bytes | None = field(default=None, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def image(self) -> np.ndarray:
        """Giải mã JPEG một lần, dùng lại cho mọi module."""
        with self._lock:
            if self._img is None:
                self._img = self._decode()
                self.height, self.width = self._img.shape[:2]
            return self._img

    def _decode(self) -> np.ndarray:
        arr = np.frombuffer(self.jpeg, dtype=np.uint8)
        try:
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR) if arr.size else None
        except cv2.error:  # kích thước ghi trong header vượt giới hạn của OpenCV
            img = None
        if img is None:
            raise ValueError("JPEG không hợp lệ")
        return img

    def peek(self) -> np.ndarray:
        """Như `image` nhưng không giữ ảnh đã giải mã trong khung (ảnh thô lớn gấp khoảng 40 lần JPEG)."""
        img = self._img
        return self._decode() if img is None else img

    def release(self) -> None:
        """Phân tích xong: bỏ ảnh đã giải mã, khung còn nằm trong ring buffer chỉ giữ JPEG."""
        with self._lock:
            if self.jpeg:
                self._img = None

    def thumbnail(self) -> bytes:
        """JPEG thu nhỏ cho lưới giám thị (tạo một lần, dùng chung cho mọi giám thị). Ảnh hỏng -> JPEG gốc."""
        if self._thumb is None:
            try:
                img = self.peek()
            except ValueError:
                return self.jpeg
            h, w = img.shape[:2]
            if w > THUMB_WIDTH:
                img = cv2.resize(img, (THUMB_WIDTH, max(1, round(h * THUMB_WIDTH / w))), interpolation=cv2.INTER_AREA)
            self._thumb = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, THUMB_QUALITY])[1].tobytes()
        return self._thumb


def sane_ts(ts: float, recv: float) -> bool:
    """Timestamp client (giây, đồng hồ server) có đáng tin so với thời điểm nhận không."""
    return -MAX_FUTURE_S <= recv - ts <= MAX_LATE_S


def parse_packet(camera: str, data: bytes, recv_ts: float | None = None) -> Frame:
    if len(data) < HEADER.size:
        raise ValueError("gói quá ngắn")
    magic, seq, ts_ms, w, h = HEADER.unpack_from(data)
    if magic != MAGIC:
        raise ValueError("sai magic")
    recv = recv_ts if recv_ts is not None else time.time()
    ts = ts_ms / 1000.0 if ts_ms > 0 else recv
    if not sane_ts(ts, recv):  # client chưa đồng bộ đồng hồ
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
            frames = list(self._frames)
        ts_list = [x.ts for x in frames]
        i = bisect.bisect_left(ts_list, ts)
        best: Frame | None = None
        best_d = tolerance
        for j in (i - 1, i):
            if 0 <= j < len(ts_list):
                d = abs(ts_list[j] - ts)
                if d <= best_d:
                    best_d, best = d, frames[j]
        return best

    def between(self, t0: float, t1: float) -> list[Frame]:
        with self._lock:
            return [f for f in self._frames if t0 <= f.ts <= t1]

    def after(self, ts: float) -> list[Frame]:
        """Các khung chụp sau `ts`, cũ trước mới sau."""
        with self._lock:
            return [f for f in self._frames if f.ts > ts]

    def _received(self, now: float, window: float) -> list[Frame]:
        with self._lock:
            return [f for f in self._frames if f.recv_ts > now - window]

    def fps(self, now: float, window: float = 3.0) -> float:
        """Số khung NHẬN được mỗi giây tính tới `now` (camera ngừng gửi thì giảm dần về 0)."""
        got = self._received(now, window)
        if not got:
            return 0.0
        with self._lock:
            first = min(f.recv_ts for f in self._frames) if self._frames else now
        return len(got) / min(window, max(1.0, now - first))

    def kbps(self, now: float, window: float = 3.0) -> float:
        return sum(len(f.jpeg) for f in self._received(now, window)) * 8 / 1000.0 / window

    def delay(self, now: float, window: float = 3.0) -> float | None:
        """Trung vị thời gian từ lúc chụp tới lúc server nhận (giây); None nếu gần đây không có khung nào."""
        got = self._received(now, window)
        return statistics.median(f.recv_ts - f.ts for f in got) if got else None

    def __len__(self) -> int:
        return len(self._frames)
