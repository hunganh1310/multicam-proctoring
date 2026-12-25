"""Theo dõi tín hiệu webcam chính, camera phụ, micro để tự tạm dừng bài thi khi mất (thuần logic, không I/O)."""
from __future__ import annotations

from .pause import CAMERA_MAIN_LOST, CAMERA_SIDE_LOST, MIC_LOST
from .sync import MAIN, SIDE

MIC = "mic"
DEVICES = (MAIN, SIDE, MIC)


class DeviceWatch:
    """`lost_s`: mất liên tục quá bấy nhiêu giây thì phải dừng bài. `signal_s`: còn coi là "có tín hiệu" khi
    gói cuối chưa cũ hơn mức này. Mọi mốc thời gian là epoch giây theo đồng hồ server (lúc nhận gói)."""

    def __init__(self, require_side: bool, lost_s: float, signal_s: float, created_at: float) -> None:
        self.require_side = require_side
        self.lost_s, self.signal_s = lost_s, signal_s
        self.created_at = created_at
        self._last: dict[str, float] = {}       # lần nhận gói gần nhất của mỗi thiết bị
        self._dropped: set[str] = set()         # WS đã đóng, chưa có gói mới
        self._main_since = created_at           # webcam chính có hình (trở lại) từ lúc nào
        self._ignored: set[str] = set()         # giám thị đã cho tiếp tục dù đang mất -> bỏ qua tới khi có gói mới

    def seen(self, dev: str, t: float) -> None:
        if dev == MAIN and not self.has_signal(MAIN, t):
            self._main_since = t
        self._last[dev] = t
        self._dropped.discard(dev)
        self._ignored.discard(dev)

    def dropped(self, cam: str) -> None:
        """WS của camera đóng; micro gửi chung kết nối với webcam chính."""
        self._dropped.add(cam)
        if cam == MAIN:
            self._dropped.add(MIC)

    def has_signal(self, dev: str, now: float) -> bool:
        return dev in self._last and dev not in self._dropped and now - self._last[dev] <= self.signal_s

    def signals(self, now: float) -> dict[str, bool | None]:
        """Thiết bị nào đang có tín hiệu; `side` = None khi không bắt buộc và chưa từng nối."""
        out: dict[str, bool | None] = {d: self.has_signal(d, now) for d in DEVICES}
        if not self.require_side and SIDE not in self._last:
            out[SIDE] = None
        return out

    def ignore_current_loss(self, now: float) -> None:
        self._ignored.update(d for d in DEVICES if not self.has_signal(d, now))

    def _is_lost(self, dev: str, now: float, since: float) -> bool:
        return dev not in self._ignored and now - max(self._last.get(dev, since), since) > self.lost_s

    def lost(self, now: float, active_since: float) -> list[str]:
        """Các lý do phải dừng bài tại `now`; ân hạn tính lại từ lúc bắt đầu làm bài / tạo bộ xử lý."""
        since = max(active_since, self.created_at)
        out = []
        if self._is_lost(MAIN, now, since):
            out.append(CAMERA_MAIN_LOST)
        if self.require_side and self._is_lost(SIDE, now, since):
            out.append(CAMERA_SIDE_LOST)
        # Webcam chính mất thì đương nhiên mất tiếng; có hình trở lại thì micro được ân hạn từ lúc đó
        if self.has_signal(MAIN, now) and self._is_lost(MIC, now, max(since, self._main_since)):
            out.append(MIC_LOST)
        return out
