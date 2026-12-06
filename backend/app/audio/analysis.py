"""Phân tích mỗi gói âm thanh: độ to RMS (dBFS) và phát hiện giọng nói (VAD).

VAD ưu tiên `webrtcvad` (gói `webrtcvad-wheels`, có wheel Windows/Linux): chia gói thành khung 20 ms,
tỉ lệ khung có giọng >= 0.5 thì coi gói có giọng. Nếu không import được thì dùng VAD đơn giản dựa trên
năng lượng + tỉ lệ đổi dấu (zero-crossing) + tỉ lệ năng lượng dải tiếng nói 300–3400 Hz.

Cả hai đều có "cổng" mức: gói nhỏ hơn max(noise_db + 6, −55 dBFS) không bao giờ coi là giọng nói
(webrtcvad hay nhận nhầm tiếng ồn nền đều là giọng).
"""
from __future__ import annotations

import logging
import math

import numpy as np

log = logging.getLogger(__name__)

try:  # pragma: no cover - phụ thuộc môi trường
    import webrtcvad  # type: ignore

    _HAS_WEBRTC = True
except Exception:  # pragma: no cover
    webrtcvad = None
    _HAS_WEBRTC = False

DB_FLOOR = -100.0
FRAME_MS = 20
SPEECH_RATIO = 0.5
GATE_ABOVE_NOISE_DB = 6.0
GATE_MIN_DB = -55.0


def rms_dbfs(pcm: np.ndarray) -> float:
    """RMS theo dBFS (0 dBFS = biên độ cực đại của PCM16). Im lặng tuyệt đối -> −100."""
    if len(pcm) == 0:
        return DB_FLOOR
    x = pcm.astype(np.float64) / 32768.0
    rms = math.sqrt(float(np.mean(x * x)))
    if rms <= 0:
        return DB_FLOOR
    return max(DB_FLOOR, 20.0 * math.log10(rms))


def _energy_vad_frame(x: np.ndarray, rate: int) -> bool:
    """VAD dự phòng cho một khung 20 ms (đã qua cổng mức)."""
    if len(x) < 8:
        return False
    xf = x.astype(np.float64)
    zcr = float(np.mean(np.abs(np.diff(np.sign(xf))) > 0))
    spec = np.abs(np.fft.rfft(xf * np.hanning(len(xf)))) ** 2
    freqs = np.fft.rfftfreq(len(xf), 1.0 / rate)
    total = float(spec.sum()) + 1e-12
    band = float(spec[(freqs >= 300) & (freqs <= 3400)].sum()) / total
    return 0.02 <= zcr <= 0.35 and band >= 0.55


class VoiceDetector:
    """Bao webrtcvad (hoặc VAD năng lượng dự phòng). Không dùng chung giữa các luồng."""

    def __init__(self, mode: int = 2, force_energy: bool = False) -> None:
        self.backend = "energy"
        self._vad = None
        if _HAS_WEBRTC and not force_energy:
            try:
                self._vad = webrtcvad.Vad(mode)
                self.backend = "webrtcvad"
            except Exception:  # pragma: no cover
                log.warning("Không khởi tạo được webrtcvad, dùng VAD năng lượng")

    def analyze(self, pcm: np.ndarray, rate: int, noise_db: float = -60.0) -> tuple[float, bool, float]:
        """Trả về (dBFS, có giọng nói, tỉ lệ khung có giọng)."""
        db = rms_dbfs(pcm)
        if db < max(noise_db + GATE_ABOVE_NOISE_DB, GATE_MIN_DB):
            return db, False, 0.0
        n = rate * FRAME_MS // 1000
        frames = [pcm[i:i + n] for i in range(0, len(pcm) - n + 1, n)]
        if not frames:
            return db, False, 0.0
        voiced = 0
        for fr in frames:
            if self._vad is not None:
                try:
                    ok = self._vad.is_speech(fr.astype("<i2").tobytes(), rate)
                except Exception:  # pragma: no cover
                    ok = _energy_vad_frame(fr, rate)
            else:
                ok = _energy_vad_frame(fr, rate)
            voiced += bool(ok)
        ratio = voiced / len(frames)
        return db, ratio >= SPEECH_RATIO, round(ratio, 2)


__all__ = ["rms_dbfs", "VoiceDetector", "DB_FLOOR"]
