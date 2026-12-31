"""Phân biệt rớt mạng với chủ động đóng, chạy qua uvicorn và TCP thật (TestClient không mô phỏng được đứt TCP)."""
import asyncio
import socket
import threading
import time
from types import SimpleNamespace

import pytest
import uvicorn
import websockets
from fastapi import FastAPI

from app.routers import ws as ws_router
from app.streaming.frames import build_packet


class FakeProcessor:
    def __init__(self):
        self.pause = SimpleNamespace(paused=False)
        self.side_source = None
        self.frames = 0
        self.closed = threading.Event()
        self.clean = None

    def push_frame(self, frame):
        self.frames += 1

    def set_connected(self, cam, ok, clean=False):
        if not ok:
            self.clean = clean
            self.closed.set()


@pytest.fixture
def server(monkeypatch):
    state = SimpleNamespace(proc=None, url="")
    monkeypatch.setattr(ws_router, "_authorize_camera_code", lambda *a: (SimpleNamespace(id=1), 0))
    monkeypatch.setattr(ws_router, "service", SimpleNamespace(
        get_processor=lambda a: state.proc, find_processor=lambda i: state.proc,
        main_conns={}, side_conns={}, candidates={}))
    app = FastAPI()
    app.include_router(ws_router.router)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    state.url = f"ws://127.0.0.1:{sock.getsockname()[1]}/ws/cam/1/main"
    srv = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    t = threading.Thread(target=srv.run, kwargs={"sockets": [sock]}, daemon=True)
    t.start()
    end = time.time() + 10
    while not srv.started and time.time() < end:
        time.sleep(0.02)
    yield state
    srv.should_exit = True
    t.join(10)


@pytest.mark.parametrize("how,frames,clean", [
    ("tcp", 3, False), (4000, 3, False), (1000, 0, True), (1001, 1, True), (1001, 20, True),
])
def test_only_deliberate_close_counts_as_clean(server, how, frames, clean):
    proc = server.proc = FakeProcessor()

    async def client():
        async with websockets.connect(server.url) as w:
            await w.recv()                                    # hello
            for i in range(frames):
                await w.send(build_packet(i, time.time(), b"x" * 8000))
            if how == "tcp":
                await w.recv()
                w.transport.abort()
            else:
                await w.close(how)

    asyncio.run(client())
    assert proc.closed.wait(5) and proc.clean is clean
    if how != "tcp":
        assert proc.frames == frames                          # các khung đã nhận trước gói đóng không bị bỏ
