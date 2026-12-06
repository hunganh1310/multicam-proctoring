"""Giới hạn số lần đăng nhập sai theo (IP, tên đăng nhập) — lưu trong bộ nhớ tiến trình."""
from __future__ import annotations

import threading
import time
from collections import deque


class LoginLimiter:
    def __init__(self, max_failures: int = 5, window_s: float = 300.0) -> None:
        self.max_failures = max_failures
        self.window_s = window_s
        self._fails: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(ip: str, username: str) -> tuple[str, str]:
        return ip or "?", (username or "").strip().lower()

    def _prune(self, q: deque[float], now: float) -> None:
        while q and q[0] <= now - self.window_s:
            q.popleft()

    def retry_after(self, ip: str, username: str, now: float | None = None) -> float:
        """Số giây phải chờ nếu đang bị khoá, 0 nếu được thử."""
        now = time.time() if now is None else now
        with self._lock:
            q = self._fails.get(self._key(ip, username))
            if not q:
                return 0.0
            self._prune(q, now)
            if len(q) < self.max_failures:
                return 0.0
            return max(1.0, q[0] + self.window_s - now)

    def fail(self, ip: str, username: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            if len(self._fails) > 10000:  # chống phình bộ nhớ
                for k in [k for k, q in self._fails.items() if not q or q[-1] <= now - self.window_s]:
                    del self._fails[k]
            q = self._fails.setdefault(self._key(ip, username), deque())
            self._prune(q, now)
            q.append(now)

    def reset(self, ip: str, username: str) -> None:
        with self._lock:
            self._fails.pop(self._key(ip, username), None)
