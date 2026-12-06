"""Máy trạng thái luật âm thanh + tạm dừng/tiếp tục bài thi (thuần logic, không I/O — dễ kiểm thử).

Ngưỡng theo hồ sơ hiệu chỉnh của thí sinh (`noise_db` khi im lặng, `speech_db` khi đọc nhỏ câu mẫu):
- LOUD_NOISE : độ to > max(speech_db + 10, −20 dBFS) liên tục >= 1,5 s -> sự kiện + TẠM DỪNG bài thi.
               Tự tiếp tục sau 5 s liên tục dưới ngưỡng; từ lần dừng thứ 4 chờ giám thị tiếp tục.
- LOUD_SPEECH: có giọng nói và độ to > speech_db + 6 dB trong >= 3 s -> sự kiện low (nhắc nói nhỏ).
- OTHER_VOICE: có giọng nói >= 2 s trong khi camera chính THẤY mặt và `mouth_moving` = False
               -> sự kiện medium. `mouth_moving` = None (không biết) không được tính là bằng chứng.
               Có giọng + miệng mấp máy + độ to dưới ngưỡng = đọc nhỏ, hợp lệ.
- MIC_LOST   : không nhận gói âm thanh > 3 s khi đang thi -> sự kiện (một lần mỗi lần mất).
"""
from __future__ import annotations

from dataclasses import dataclass, field

DEFAULT_NOISE_DB = -60.0
DEFAULT_SPEECH_DB = -30.0
NOISE_RANGE = (-90.0, -35.0)
SPEECH_MAX = -20.0
SPEECH_MIN_ABOVE_NOISE = 3.0

LOUD_ABS_MIN_DB = -20.0     # ngưỡng ồn không bao giờ thấp hơn mức này
LOUD_ABOVE_SPEECH = 10.0
SPEECH_LOUD_ABOVE = 6.0

LOUD_NEED_S = 1.5
LOUD_GAP_S = 0.3            # cho phép hụt một gói (200 ms) giữa đoạn ồn
QUIET_RESUME_S = 5.0
SPEECH_LOUD_NEED_S = 3.0
OTHER_VOICE_NEED_S = 2.0
SPEECH_GAP_S = 0.6          # khoảng ngắt tự nhiên giữa các từ
MIC_LOST_S = 3.0
MANUAL_RESUME_FROM = 4      # lần dừng thứ 4 trở đi phải chờ giám thị
EPS = 1e-6                  # sai số cộng dồn số thực khi so thời lượng

AUDIO_EVENT_TYPES = ("LOUD_NOISE", "LOUD_SPEECH", "OTHER_VOICE", "MIC_LOST")


@dataclass
class AudioProfile:
    noise_db: float = DEFAULT_NOISE_DB
    speech_db: float = DEFAULT_SPEECH_DB

    @property
    def loud_db(self) -> float:
        return max(self.speech_db + LOUD_ABOVE_SPEECH, LOUD_ABS_MIN_DB)

    @property
    def speech_loud_db(self) -> float:
        return self.speech_db + SPEECH_LOUD_ABOVE

    def to_dict(self) -> dict:
        return {"noise_db": round(self.noise_db, 1), "speech_db": round(self.speech_db, 1),
                "loud_db": round(self.loud_db, 1), "speech_loud_db": round(self.speech_loud_db, 1)}

    @classmethod
    def from_json(cls, d: dict | None) -> AudioProfile:
        if not isinstance(d, dict):
            return cls()
        try:
            return clamp_profile(float(d.get("noise_db", DEFAULT_NOISE_DB)),
                                 float(d.get("speech_db", DEFAULT_SPEECH_DB)))[0]
        except (TypeError, ValueError):
            return cls()


def clamp_profile(noise_db: float, speech_db: float) -> tuple[AudioProfile, bool]:
    """Kẹp giá trị client tự đo về khoảng hợp lý. Trả về (hồ sơ, có phải kẹp không).

    noise_db ∈ [−90, −35]; speech_db ∈ [noise_db + 3, −20] (đọc nhỏ không thể to hơn −20 dBFS,
    nếu không ngưỡng ồn sẽ vượt mức thực tế và luật LOUD_NOISE mất tác dụng)."""
    n = min(max(noise_db, NOISE_RANGE[0]), NOISE_RANGE[1])
    s = min(max(speech_db, n + SPEECH_MIN_ABOVE_NOISE), SPEECH_MAX)
    return AudioProfile(n, s), (n != noise_db or s != speech_db)


@dataclass
class AudioAction:
    kind: str                  # "event" | "pause" | "resume"
    type: str = ""             # loại sự kiện / lý do
    ts: float = 0.0
    start_ts: float = 0.0
    details: dict = field(default_factory=dict)


class _Span:
    """Một giai đoạn "dương tính" liên tục, cho phép hở tối đa `gap` giây."""

    def __init__(self, gap: float) -> None:
        self.gap = gap
        self.start: float | None = None
        self.last_end = -1e18
        self.fired = False

    def feed(self, ts: float, end: float, positive: bool) -> float:
        if positive:
            if self.start is None or ts - self.last_end > self.gap:
                self.start, self.fired = ts, False
            self.last_end = end
        elif self.start is not None and end - self.last_end > self.gap:
            self.reset()
        return (self.last_end - self.start) if self.start is not None else 0.0

    def reset(self) -> None:
        self.start, self.last_end, self.fired = None, -1e18, False


class AudioMonitor:
    def __init__(self, profile: AudioProfile | None = None, *, paused: bool = False, pause_count: int = 0) -> None:
        self.profile = profile or AudioProfile()
        self.paused = paused
        self.pause_count = pause_count
        self.pause_reason: str | None = "LOUD_NOISE" if paused else None
        self.manual = paused and pause_count >= MANUAL_RESUME_FROM
        self.quiet_since: float | None = None
        self.loud = _Span(LOUD_GAP_S)
        self.loud_speech = _Span(SPEECH_GAP_S)
        self.other_voice = _Span(SPEECH_GAP_S)
        self.mic_lost = False

    # ------------------------------------------------------------------
    def update(self, ts: float, dur: float, db: float, speech: bool,
               face_present: bool | None = None, mouth_moving: bool | None = None) -> list[AudioAction]:
        """Một gói âm thanh [ts, ts+dur] đã phân tích. Trả về các hành động cần thực hiện."""
        p = self.profile
        end = ts + dur
        acts: list[AudioAction] = []
        self.mic_lost = False

        # --- LOUD_NOISE -> tạm dừng ---
        loud = db > p.loud_db
        d = self.loud.feed(ts, end, loud)
        if loud and d >= LOUD_NEED_S - EPS and not self.loud.fired:
            self.loud.fired = True
            if not self.paused:
                acts.append(AudioAction("event", "LOUD_NOISE", end, self.loud.start,
                                        {"db": round(db, 1), "threshold_db": round(p.loud_db, 1),
                                         "duration_s": round(d, 2)}))
                acts.append(self._pause("LOUD_NOISE", end))
        # --- đếm thời gian yên lặng để tự tiếp tục ---
        if loud:
            self.quiet_since = None
        elif self.quiet_since is None:
            self.quiet_since = ts
        if (self.paused and not self.manual and self.quiet_since is not None
                and end - self.quiet_since >= QUIET_RESUME_S - EPS):
            acts.append(self._resume(end, "auto"))

        # --- LOUD_SPEECH ---
        ls = bool(speech) and db > p.speech_loud_db
        d = self.loud_speech.feed(ts, end, ls)
        if ls and d >= SPEECH_LOUD_NEED_S - EPS and not self.loud_speech.fired and not self.paused:
            self.loud_speech.fired = True
            acts.append(AudioAction("event", "LOUD_SPEECH", end, self.loud_speech.start,
                                    {"db": round(db, 1), "threshold_db": round(p.speech_loud_db, 1),
                                     "duration_s": round(d, 2)}))

        # --- OTHER_VOICE: có giọng nhưng miệng thí sinh không mấp máy (None = không kết luận) ---
        ov = bool(speech) and face_present is True and mouth_moving is False
        d = self.other_voice.feed(ts, end, ov)
        if ov and d >= OTHER_VOICE_NEED_S - EPS and not self.other_voice.fired and not self.paused:
            self.other_voice.fired = True
            acts.append(AudioAction("event", "OTHER_VOICE", end, self.other_voice.start,
                                    {"db": round(db, 1), "duration_s": round(d, 2), "mouth_moving": False}))
        return acts

    def check_mic(self, now: float, last_recv: float | None, since: float) -> list[AudioAction]:
        """MIC_LOST khi không nhận gói > 3 s (tính từ max(gói cuối, lúc bắt đầu theo dõi))."""
        ref = max(last_recv if last_recv is not None else -1e18, since)
        if now - ref > MIC_LOST_S and not self.mic_lost:
            self.mic_lost = True
            return [AudioAction("event", "MIC_LOST", now, ref if ref > 0 else now,
                                {"silence_s": round(now - ref, 1) if ref > 0 else None})]
        return []

    def manual_resume(self, ts: float) -> AudioAction | None:
        """Giám thị cho tiếp tục (bất kể số lần dừng)."""
        if not self.paused:
            return None
        return self._resume(ts, "proctor")

    # ------------------------------------------------------------------
    def _pause(self, reason: str, ts: float) -> AudioAction:
        self.paused = True
        self.pause_count += 1
        self.pause_reason = reason
        self.manual = self.pause_count >= MANUAL_RESUME_FROM
        self.quiet_since = None
        return AudioAction("pause", reason, ts, ts, {"pause_count": self.pause_count, "manual_resume": self.manual})

    def _resume(self, ts: float, by: str) -> AudioAction:
        self.paused = False
        self.pause_reason = None
        self.manual = False
        self.quiet_since = None
        return AudioAction("resume", by, ts, ts, {"pause_count": self.pause_count})


__all__ = ["AudioMonitor", "AudioProfile", "AudioAction", "clamp_profile", "AUDIO_EVENT_TYPES"]
