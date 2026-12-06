"""Tín hiệu âm thanh tổng hợp cho kiểm thử/giả lập (không dùng trong đường xử lý thật).

- `silence`: tiếng ồn nền rất nhỏ (~ −65 dBFS).
- `speech` : "giọng nói giả" — chuỗi hài âm có cao độ dao động quanh 140 Hz, đường bao âm tiết ~4 Hz,
             lọc qua 3 formant cố định; mức RMS chọn được (mặc định −38 dBFS ≈ đọc nhỏ).
- `loud`   : nhiễu trắng lớn (~ −10 dBFS).
"""
from __future__ import annotations

import numpy as np

RATE = 8000


def _scale_to_db(x: np.ndarray, db: float) -> np.ndarray:
    rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) or 1e-9
    y = x * (10 ** (db / 20.0) / rms)
    return np.clip(y * 32768.0, -32768, 32767).astype(np.int16)


def silence(n: int, db: float = -65.0, rng: np.random.Generator | None = None) -> np.ndarray:
    rng = rng or np.random.default_rng(0)
    return _scale_to_db(rng.standard_normal(n), db)


def loud_noise(n: int, db: float = -10.0, rng: np.random.Generator | None = None) -> np.ndarray:
    rng = rng or np.random.default_rng(1)
    return _scale_to_db(rng.standard_normal(n), db)


def speech(n: int, db: float = -38.0, t0: float = 0.0, rate: int = RATE) -> np.ndarray:
    """Giọng nói giả (pha theo thời gian tuyệt đối t0 để ghép các gói liền mạch).

    Âm tiết ~4 Hz với nguyên âm đổi luân phiên (formant /a/, /i/, /u/), nghỉ ngắn giữa các "từ";
    mức `db` là RMS của đoạn có tiếng (không tính khoảng nghỉ)."""
    t = t0 + np.arange(n) / rate
    f0 = 135.0 + 30.0 * np.sin(2 * np.pi * 0.6 * t) + 10.0 * np.sin(2 * np.pi * 3.1 * t)
    phase = 2 * np.pi * np.cumsum(f0) / rate + 2 * np.pi * 135.0 * t0
    vowels = (((700, 130), (1200, 180), (2600, 300)),   # /a/
              ((300, 80), (2300, 250), (3000, 300)),    # /i/
              ((320, 80), (800, 150), (2400, 300)))     # /u/
    syl = np.floor(t * 4.0).astype(int)
    sig = np.zeros(n)
    for vi, formants in enumerate(vowels):
        mask = (syl % 3) == vi
        if not mask.any():
            continue
        part = np.zeros(int(mask.sum()))
        ph = phase[mask]
        for k in range(1, 28):
            fk = k * 135.0
            if fk > rate / 2 - 200:
                break
            gain = sum(np.exp(-((fk - fc) / bw) ** 2) for fc, bw in formants) + 0.03
            part += gain * np.sin(k * ph)
        sig[mask] = part
    env = np.sin(np.pi * ((t * 4.0) % 1.0)) ** 1.5            # mỗi âm tiết lên-xuống
    env *= ((t % 1.3) < 1.05)                                 # nghỉ 0,25 s giữa các "từ"
    voiced = env > 0.05
    ref = float(np.sqrt(np.mean((sig * env)[voiced] ** 2))) if voiced.any() else 1.0
    y = sig * env * (10 ** (db / 20.0) / (ref or 1e-9)) * 32768.0
    noise = silence(n, db=-65.0, rng=np.random.default_rng(int(t0 * 1000) % 2**31))
    return np.clip(y + noise, -32768, 32767).astype(np.int16)


def make(kind: str, n: int, t0: float = 0.0, rng: np.random.Generator | None = None) -> np.ndarray:
    if kind == "loud":
        return loud_noise(n, rng=rng)
    if kind == "speech":
        return speech(n, t0=t0)
    if kind == "speech_loud":
        return speech(n, db=-22.0, t0=t0)
    return silence(n, rng=rng)


__all__ = ["silence", "loud_noise", "speech", "make", "RATE"]
