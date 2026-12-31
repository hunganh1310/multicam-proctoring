"""Gói âm thanh `AUD1` trên WS camera chính, ring buffer âm thanh theo thời gian và ghi WAV."""
from __future__ import annotations

import bisect
import struct
import threading
import time
import wave
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..streaming.frames import sane_ts
from .codec import mulaw_decode, mulaw_encode

# Cùng header với gói khung hình (`<4sIdHH`, 20 byte) nhưng magic khác:
#   magic 'AUD1' | seq uint32 | ts float64 (ms, đồng hồ server, mẫu đầu tiên) | rate uint16 | channels uint16
#   phần còn lại: μ-law 8 bit. Mỗi gói = một mốc lưới P (200 ms = 1600 mẫu ở 8 kHz).
HEADER = struct.Struct("<4sIdHH")
MAGIC = b"AUD1"
SAMPLE_RATE = 8000
CHANNELS = 1
MAX_PAYLOAD = SAMPLE_RATE  # tối đa 1 s mỗi gói


@dataclass
class AudioChunk:
    seq: int
    ts: float              # thời điểm mẫu đầu tiên (giây, đồng hồ server)
    recv_ts: float
    pcm: np.ndarray        # int16 mono
    rate: int = SAMPLE_RATE
    # kết quả phân tích (gán sau)
    db: float | None = None
    speech: bool | None = None
    vad_ratio: float | None = None
    extra: dict = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return len(self.pcm) / float(self.rate)

    @property
    def end_ts(self) -> float:
        return self.ts + self.duration


def is_audio_packet(data: bytes) -> bool:
    return len(data) >= 4 and data[:4] == MAGIC


def parse_audio_packet(data: bytes, recv_ts: float | None = None) -> AudioChunk:
    if len(data) <= HEADER.size:
        raise ValueError("gói âm thanh quá ngắn")
    magic, seq, ts_ms, rate, channels = HEADER.unpack_from(data)
    if magic != MAGIC:
        raise ValueError("sai magic")
    if rate != SAMPLE_RATE or channels != CHANNELS:
        raise ValueError("chỉ hỗ trợ 8000 Hz mono")
    payload = data[HEADER.size:]
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("gói âm thanh quá dài")
    pcm = mulaw_decode(bytes(payload))
    recv = recv_ts if recv_ts is not None else time.time()
    dur = len(pcm) / float(rate)
    ts = ts_ms / 1000.0 if ts_ms > 0 else recv - dur
    if not sane_ts(ts, recv):  # client chưa đồng bộ đồng hồ -> dùng thời điểm nhận
        ts = recv - dur
    return AudioChunk(seq, ts, recv, pcm, rate)


def build_audio_packet(seq: int, ts: float, pcm: np.ndarray, rate: int = SAMPLE_RATE) -> bytes:
    """`ts` tính bằng giây (đồng hồ server)."""
    return HEADER.pack(MAGIC, seq, ts * 1000.0, rate, CHANNELS) + mulaw_encode(pcm)


class AudioRingBuffer:
    """Giữ các gói âm thanh trong `seconds` giây gần nhất, sắp theo ts."""

    def __init__(self, seconds: float = 12.0) -> None:
        self.seconds = seconds
        self._chunks: deque[AudioChunk] = deque()
        self._lock = threading.Lock()
        self.total = 0
        self.last_recv: float | None = None

    def push(self, c: AudioChunk) -> None:
        with self._lock:
            self.last_recv = c.recv_ts
            if self._chunks and c.ts < self._chunks[-1].ts:
                if c.ts < self._chunks[0].ts:
                    return
                idx = bisect.bisect_right([x.ts for x in self._chunks], c.ts)
                self._chunks.insert(idx, c)
            else:
                self._chunks.append(c)
            self.total += 1
            cutoff = self._chunks[-1].end_ts - self.seconds
            while self._chunks and self._chunks[0].end_ts < cutoff:
                self._chunks.popleft()

    def latest(self) -> AudioChunk | None:
        with self._lock:
            return self._chunks[-1] if self._chunks else None

    def between(self, t0: float, t1: float) -> list[AudioChunk]:
        with self._lock:
            return [c for c in self._chunks if c.end_ts > t0 and c.ts < t1]

    def kbps(self, window: float = 3.0) -> float:
        with self._lock:
            if not self._chunks:
                return 0.0
            t_end = self._chunks[-1].end_ts
            n = sum(len(c.pcm) for c in self._chunks if c.ts >= t_end - window)  # 1 byte μ-law / mẫu
        return round(n * 8 / 1000.0 / window, 1)

    def render(self, t0: float, t1: float, rate: int = SAMPLE_RATE) -> np.ndarray | None:
        """Ghép PCM trong [t0, t1] theo ts (chỗ thiếu gói điền 0). None nếu không có mẫu nào."""
        chunks = self.between(t0, t1)
        if not chunks:
            return None
        n = int(round((t1 - t0) * rate))
        out = np.zeros(max(0, n), dtype=np.int16)
        for c in chunks:
            start = int(round((c.ts - t0) * rate))
            a, b = max(0, start), min(n, start + len(c.pcm))
            if b > a:
                out[a:b] = c.pcm[a - start:b - start]
        # cắt phần im lặng do không có gói ở hai đầu
        first = max(0, int(round((chunks[0].ts - t0) * rate)))
        last = min(n, int(round((chunks[-1].end_ts - t0) * rate)))
        return out[first:last] if last > first else None

    def __len__(self) -> int:
        return len(self._chunks)


def write_wav(path: Path, pcm: np.ndarray, rate: int = SAMPLE_RATE) -> None:
    """Ghi WAV PCM16 mono."""
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.astype("<i2").tobytes())


__all__ = [
    "AudioChunk", "AudioRingBuffer", "parse_audio_packet", "build_audio_packet", "is_audio_packet",
    "write_wav", "SAMPLE_RATE", "MAGIC",
]
