"""Hàng gửi riêng của mỗi giám thị: một người mạng chậm không làm nghẽn người khác, ảnh cũ không bị dồn lại.

- Thông điệp JSON gửi theo thứ tự; `status` của cùng một lượt thi chỉ giữ bản mới nhất.
- Ảnh trực tiếp chỉ giữ khung mới nhất của mỗi camera. Trình duyệt báo đã nhận (`ack`) và server giới hạn số byte
  đang trên đường, vì chờ TCP thôi thì chưa đủ: các bộ đệm (hệ điều hành, Caddy) chứa được nhiều giây hình cũ.

Chỉ dùng trong event loop.
"""
from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import dataclass, field

from fastapi import WebSocket

log = logging.getLogger(__name__)

MAX_INFLIGHT_BYTES = 48 * 1024   # ảnh đã gửi mà trình duyệt chưa báo nhận (≈ 0,8 s ở 500 kbps)
MAX_TEXTS = 1000                 # quá mức này: kết nối coi như đã chết
SEND_TIMEOUT_S = 20.0


@dataclass(eq=False)
class ProctorClient:
    ws: WebSocket
    user_id: int
    subscriptions: set[int] = field(default_factory=set)   # attempt xem ảnh trực tiếp
    full_rate: set[int] = field(default_factory=set)        # attempt xem ở tốc độ cao
    acks: bool = False                                      # trình duyệt có báo nhận ảnh (giao diện cũ thì không)
    dead: bool = False
    offered: dict[tuple[int, int], float] = field(default_factory=dict)  # ts khung mới nhất đã xếp hàng mỗi camera
    _texts: deque[list] = field(default_factory=deque)                   # [text | None nếu đã bị thay]
    _latest: dict[object, list] = field(default_factory=dict)            # khoá -> mục đang chờ trong _texts
    _frames: dict[tuple[int, int], bytes] = field(default_factory=dict)
    _inflight: deque[int] = field(default_factory=deque)
    _wake: asyncio.Event = field(default_factory=asyncio.Event)

    def subscribe(self, attempts: set[int], full_rate: set[int], acks: bool) -> None:
        self.subscriptions, self.full_rate, self.acks = attempts, full_rate, acks
        self._frames = {k: v for k, v in self._frames.items() if k[0] in attempts}
        self.offered = {k: v for k, v in self.offered.items() if k[0] in attempts}

    def send_text(self, text: str, key: object = None) -> None:
        """Xếp hàng một thông điệp. `key`: thay bản đang chờ cùng khoá (bản mới vẫn đứng cuối hàng)."""
        if self.dead:
            return
        item = [text]
        if key is not None:
            old = self._latest.get(key)
            if old is not None:
                old[0] = None
            self._latest[key] = item
        self._texts.append(item)
        if len(self._texts) > MAX_TEXTS:
            self.dead = True
        self._wake.set()

    def offer_frame(self, key: tuple[int, int], data: bytes) -> None:
        """Đặt khung mới nhất của camera `key` = (attempt_id, chỉ số camera), thay khung cũ chưa kịp gửi."""
        self._frames[key] = data
        self._wake.set()

    def on_ack(self, n: int) -> None:
        """Trình duyệt đã nhận thêm `n` ảnh."""
        for _ in range(min(n, len(self._inflight))):
            self._inflight.popleft()
        self._wake.set()

    def _next(self) -> str | bytes | None:
        while self._texts:
            item = self._texts.popleft()
            if item[0] is not None:
                return item[0]
        self._latest.clear()  # không còn mục nào đang chờ
        if self._frames and (not self._inflight or sum(self._inflight) < MAX_INFLIGHT_BYTES):
            key = next(iter(self._frames))
            data = self._frames.pop(key)
            if self.acks:
                self._inflight.append(len(data))
            return data
        return None

    async def run(self) -> None:
        """Vòng gửi; kết thúc khi kết nối hỏng hoặc quá chậm (khi đó đóng WS để trình duyệt tự nối lại)."""
        try:
            while not self.dead:
                await self._wake.wait()
                self._wake.clear()
                while not self.dead and (m := self._next()) is not None:
                    send = self.ws.send_text(m) if isinstance(m, str) else self.ws.send_bytes(m)
                    await asyncio.wait_for(send, SEND_TIMEOUT_S)
        except Exception:  # noqa: BLE001 - kết nối đã đóng hoặc nghẽn quá lâu
            log.debug("Ngừng gửi cho giám thị %s", self.user_id, exc_info=True)
        self.dead = True
        try:
            await asyncio.wait_for(self.ws.close(code=1013), 5.0)
        except Exception:  # noqa: BLE001 - kết nối đã đóng
            pass
