"""Trạng thái tạm dừng của một lượt thi: nguồn sự thật duy nhất (thuần logic, không I/O).

Bộ xử lý đang chạy giữ một `PauseState`; khi không có bộ xử lý thì dựng lại từ CSDL bằng `from_attempt`.
- `LOUD_NOISE`: tự tiếp tục khi yên lặng, trừ lần dừng VÌ ỒN thứ 4 trở đi.
- Các lý do còn lại là thủ công: chỉ giám thị cho tiếp tục, và ghi đè lý do ồn.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from ..models import Attempt
from ..utils import as_utc

PROCTOR = "PROCTOR"
CAMERA_MAIN_LOST = "CAMERA_MAIN_LOST"
CAMERA_SIDE_LOST = "CAMERA_SIDE_LOST"
MIC_LOST = "MIC_LOST"
LOUD_NOISE = "LOUD_NOISE"
PRIORITY = (PROCTOR, CAMERA_MAIN_LOST, CAMERA_SIDE_LOST, MIC_LOST, LOUD_NOISE)   # lý do chính = lý do đứng trước

NOISE_MANUAL_FROM = 4      # lần dừng vì ồn thứ 4 trở đi phải chờ giám thị

_TEXT = {
    PROCTOR: "Giám thị đã tạm dừng bài thi. Hãy ngồi tại chỗ, giữ nguyên camera và micro.",
    CAMERA_MAIN_LOST: "Mất hình từ webcam. Hãy kiểm tra webcam và kết nối mạng.",
    CAMERA_SIDE_LOST: "Mất hình từ camera phụ. Hãy kiểm tra camera phụ và mở lại trang camera nếu cần.",
    MIC_LOST: "Không nhận được âm thanh. Hãy kiểm tra micro và quyền dùng micro của trình duyệt.",
    LOUD_NOISE: "Bài thi tạm dừng do tiếng ồn lớn. Hãy giữ yên lặng.",
}


@dataclass
class PauseState:
    paused_at: float | None = None      # epoch giây (đồng hồ server)
    total_s: float = 0.0                # tổng thời gian các lần dừng đã kết thúc
    count: int = 0                      # số lần dừng vì mọi lý do
    noise_count: int = 0                # riêng số lần dừng vì ồn
    reasons: tuple[str, ...] = ()       # mọi lý do từ lúc dừng, giữ tới khi tiếp tục, sắp theo PRIORITY

    @classmethod
    def from_attempt(cls, a: Attempt) -> PauseState:
        pa = as_utc(a.paused_at)
        return cls(pa.timestamp() if pa else None, float(a.paused_total_s or 0.0), int(a.pause_count or 0),
                   int(a.noise_pause_count or 0),
                   (a.pause_reason or LOUD_NOISE,) if pa else ())   # dữ liệu cũ không ghi lý do: chỉ có dừng vì ồn

    def save_to(self, a: Attempt) -> None:
        a.paused_at = datetime.fromtimestamp(self.paused_at, timezone.utc) if self.paused_at is not None else None
        a.paused_total_s, a.pause_count, a.noise_pause_count = self.total_s, self.count, self.noise_count
        a.pause_reason = self.reason

    @property
    def paused(self) -> bool:
        return self.paused_at is not None

    @property
    def reason(self) -> str | None:
        return self.reasons[0] if self.reasons else None

    @property
    def manual(self) -> bool:
        """Đang dừng và chỉ giám thị mở lại được."""
        return self.paused and (self.reason != LOUD_NOISE or self.noise_count >= NOISE_MANUAL_FROM)

    def total_at(self, now: float) -> float:
        """Tổng thời gian dừng, gồm cả lần dừng đang diễn ra."""
        return self.total_s + (max(0.0, now - self.paused_at) if self.paused_at is not None else 0.0)

    def add(self, reason: str, now: float) -> bool:
        """Dừng vì `reason`; đang dừng sẵn thì chỉ thêm lý do (không tính lần mới). False nếu không có gì đổi."""
        if reason in self.reasons or (reason == LOUD_NOISE and self.paused):
            return False
        if not self.paused:
            self.paused_at = now
            self.count += 1
            self.noise_count += reason == LOUD_NOISE
        self.reasons = tuple(r for r in PRIORITY if r == reason or (r in self.reasons and r != LOUD_NOISE))
        return True

    def proctor_pause(self, now: float) -> bool:
        """Giám thị tạm dừng; False nếu đang dừng thủ công sẵn."""
        return not self.manual and self.add(PROCTOR, now)

    def clear(self, now: float) -> bool:
        """Tiếp tục, chốt thời gian dừng. False nếu không đang dừng."""
        if not self.paused:
            return False
        self.total_s, self.paused_at, self.reasons = self.total_at(now), None, ()
        return True

    def info(self) -> dict:
        """Các trường dùng chung trong `info` của thí sinh và `status` của giám thị."""
        return {"paused": self.paused, "pause_reason": self.reason, "pause_reasons": list(self.reasons),
                "pause_count": self.count, "pause_manual": self.manual}

    def message(self, by: str = "") -> dict:
        """Thông điệp WS theo trạng thái hiện tại; `by` = "auto" | "proctor" khi vừa tiếp tục."""
        if not self.paused:
            return {"type": "resume", "pause_count": self.count, "by": by}
        tail = ("vui lòng chờ giám thị cho tiếp tục." if self.manual
                else "bài thi sẽ tự tiếp tục khi yên lặng 5 giây.")
        return {"type": "pause", "reason": self.reason, "reasons": list(self.reasons), "pause_count": self.count,
                "manual_resume": self.manual,
                "message": " ".join([*(_TEXT[r] for r in self.reasons), f"Đồng hồ làm bài đang dừng, {tail}"])}
