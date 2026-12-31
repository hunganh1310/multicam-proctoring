"""Hàng gửi của giám thị: chỉ giữ hình mới nhất, giới hạn hình đang trên đường, không chặn người khác."""
import asyncio

from app.streaming.outbox import MAX_TEXTS, ProctorClient


class FakeWs:
    def __init__(self):
        self.sent, self.closed = [], None
        self.gate = asyncio.Event()
        self.gate.set()

    async def send_text(self, m):
        await self.gate.wait()
        self.sent.append(m)

    send_bytes = send_text

    async def close(self, code):
        self.closed = code


def with_client(body, **kw):
    async def go():
        ws = FakeWs()
        c = ProctorClient(ws, 1, **kw)
        task = asyncio.create_task(c.run())
        await body(ws, c)
        task.cancel()
    asyncio.run(go())


async def settle():
    for _ in range(20):
        await asyncio.sleep(0)


def test_slow_client_skips_stale_frames_and_statuses():
    async def body(ws, c):
        ws.gate.clear()                                  # mạng nghẽn
        c.send_text("dang gui")
        await settle()
        for i in range(50):
            c.offer_frame((1, 0), b"f%d" % i)
            c.send_text(f"status{i}", key=1)
        c.send_text("alert")
        c.send_text("status-cuoi", key=1)
        ws.gate.set()
        await settle()
        assert ws.sent == ["dang gui", "alert", "status-cuoi", b"f49"]
    with_client(body)


def test_frames_wait_for_ack_but_texts_do_not():
    async def body(ws, c):
        for i in range(5):
            c.offer_frame((i, 0), bytes([i]) * 20_000)
        await settle()
        assert len(ws.sent) == 3                          # 60 KB chưa được báo nhận -> giữ lại
        c.send_text("alert")
        await settle()
        assert ws.sent[-1] == "alert" and len(ws.sent) == 4
        c.on_ack(1)
        c.on_ack(99)                                      # số vô lý không gây lỗi
        await settle()
        assert len(ws.sent) == 6
    with_client(body, acks=True)


def test_old_frontend_without_ack_is_not_blocked():
    async def body(ws, c):
        for i in range(5):
            c.offer_frame((i, 0), b"x" * 40_000)
        await settle()
        assert len(ws.sent) == 5
    with_client(body)


def test_dead_client_is_closed():
    async def body(ws, c):
        ws.gate.clear()
        for i in range(MAX_TEXTS + 2):
            c.send_text(str(i))
        ws.gate.set()
        await settle()
        assert c.dead and ws.closed == 1013
    with_client(body)
