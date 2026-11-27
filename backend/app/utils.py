from __future__ import annotations

import socket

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
