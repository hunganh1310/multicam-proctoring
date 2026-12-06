"""Mã hoá/giải mã μ-law (G.711) bằng numpy — không phụ thuộc `audioop` (bị gỡ khỏi Python 3.13).

Chuẩn G.711 μ-law: PCM 16 bit có dấu <-> 8 bit, BIAS = 0x84, kẹp biên độ 32635.
Bảng giải mã 256 phần tử; bảng mã hoá 65536 phần tử (64 KB) tính sẵn một lần khi import.
Frontend (AudioWorklet) phải dùng đúng thuật toán chuẩn này để tương thích.
"""
from __future__ import annotations

import numpy as np

BIAS = 0x84
CLIP = 32635


def _build_decode_table() -> np.ndarray:
    u = (~np.arange(256, dtype=np.int32)) & 0xFF
    sign = u & 0x80
    exponent = (u >> 4) & 0x07
    mantissa = u & 0x0F
    mag = (((mantissa << 3) + BIAS) << exponent) - BIAS
    return np.where(sign != 0, -mag, mag).astype(np.int16)


def _encode_array(x: np.ndarray) -> np.ndarray:
    """Thuật toán mã hoá chuẩn, vectơ hoá (đầu vào int32 trong [-32768, 32767])."""
    x = x.astype(np.int32)
    sign = np.where(x < 0, 0x80, 0).astype(np.int32)
    mag = np.minimum(np.abs(x), CLIP) + BIAS
    # exponent = vị trí bit cao nhất của (mag >> 7), trong [0, 7]
    exponent = np.zeros_like(mag)
    v = mag >> 7
    for e in range(1, 8):
        exponent = np.where(v >= (1 << e), e, exponent)
    mantissa = (mag >> (exponent + 3)) & 0x0F
    return ((~(sign | (exponent << 4) | mantissa)) & 0xFF).astype(np.uint8)


DECODE_TABLE = _build_decode_table()
ENCODE_TABLE = _encode_array(np.arange(-32768, 32768, dtype=np.int32))


def mulaw_decode(data: bytes | np.ndarray) -> np.ndarray:
    """bytes μ-law -> mảng int16 PCM."""
    u = np.frombuffer(data, dtype=np.uint8) if isinstance(data, (bytes, bytearray, memoryview)) else data.astype(np.uint8)
    return DECODE_TABLE[u]


def mulaw_encode(pcm: np.ndarray) -> bytes:
    """Mảng int16 PCM -> bytes μ-law."""
    idx = pcm.astype(np.int32) + 32768
    return ENCODE_TABLE[idx].tobytes()


__all__ = ["mulaw_decode", "mulaw_encode", "DECODE_TABLE", "ENCODE_TABLE"]
