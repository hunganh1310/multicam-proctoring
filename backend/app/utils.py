from __future__ import annotations

import socket
from datetime import datetime, timezone

from .config import get_settings


def lan_ip() -> str:
    s = get_settings()
    if s.host_lan_ip:
        return s.host_lan_ip
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))  # không gửi gói nào, chỉ để hệ điều hành chọn interface
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def public_base_url() -> str:
    s = get_settings()
    if s.public_base_url:
        return s.public_base_url.rstrip("/")
    return f"https://{lan_ip()}:{s.port}"


def as_utc(dt: datetime | None) -> datetime | None:
    """SQLite trả datetime không có tzinfo -> coi là UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def remaining_seconds(duration_s: float, started_at: datetime | None, now: datetime,
                      paused_total_s: float = 0.0, paused_at: datetime | None = None) -> float:
    """Thời gian làm bài còn lại (giây), đã trừ thời gian tạm dừng.

    Thời gian đã làm = (now − started_at) − paused_total_s − (now − paused_at nếu đang dừng).
    Nghĩa là hạn nộp lùi thêm đúng tổng thời gian dừng; khi đang dừng, đồng hồ đứng yên."""
    started = as_utc(started_at)
    if started is None:
        return float(duration_s)
    elapsed = (now - started).total_seconds() - float(paused_total_s or 0.0)
    pa = as_utc(paused_at)
    if pa is not None:
        elapsed -= max(0.0, (now - pa).total_seconds())
    return max(0.0, float(duration_s) - elapsed)
