"""Giả lập mạng yếu: proxy TCP có giới hạn băng thông, độ trễ, dao động trễ và khoảng đứng mạng, đặt giữa thí sinh /
giám thị và server. Chỉ dùng để kiểm thử.

    python run.py --http 8000
    python scripts/weak_network_proxy.py --listen 9001 --target 8000 --kbps 600 --delay 80 --jitter 150 --stall 15:3
    python scripts/simulate_client.py --server http://localhost:9001 --user sv01 --main a.mp4 --side b.mp4 --loop

`--kbps`: mỗi chiều của MỖI kết nối. `--stall 15:3`: cứ 15 s thì mạng đứng hẳn 3 s. `--cut N`: đứt mọi kết nối (RST) mỗi N s.
"""
from __future__ import annotations

import argparse
import asyncio
import random
import time

CHUNK = 4096
QUEUE_BYTES = 128 * 1024     # bộ đệm của "đường truyền"; đầy thì phía gửi bị chặn như TCP thật


class Link:
    def __init__(self, a: argparse.Namespace) -> None:
        self.a = a
        self.t0 = time.monotonic()
        self.writers: set[asyncio.StreamWriter] = set()

    async def pipe(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        a, q = self.a, asyncio.Queue(maxsize=max(1, QUEUE_BYTES // CHUNK))

        async def read() -> None:
            busy_until = 0.0
            while data := await r.read(CHUNK):
                now = time.monotonic()
                busy_until = max(busy_until, now) + (len(data) * 8 / 1000 / a.kbps if a.kbps else 0.0)
                await q.put((busy_until + (a.delay + random.random() * a.jitter) / 1000, data))
                if busy_until - now > 0.05:
                    await asyncio.sleep(busy_until - now - 0.05)
            await q.put((0.0, b""))

        async def write() -> None:
            while True:
                due, data = await q.get()
                await asyncio.sleep(max(0.0, due - time.monotonic()))
                if a.stall:
                    every, dur = a.stall
                    phase = (time.monotonic() - self.t0) % every
                    if phase > every - dur:
                        await asyncio.sleep(every - phase)
                if not data:
                    return
                w.write(data)
                await w.drain()

        tasks = [asyncio.create_task(read()), asyncio.create_task(write())]
        try:
            await asyncio.gather(*tasks)
        except (ConnectionError, OSError):
            pass
        finally:
            for t in tasks:
                t.cancel()
            w.close()

    async def handle(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            r2, w2 = await asyncio.open_connection("127.0.0.1", self.a.target)
        except OSError:
            w.close()
            return
        self.writers |= {w, w2}
        await asyncio.gather(self.pipe(r, w2), self.pipe(r2, w))
        self.writers -= {w, w2}

    async def cutter(self) -> None:
        while self.a.cut:
            await asyncio.sleep(self.a.cut)
            for w in list(self.writers):
                w.transport.abort()


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--listen", type=int, default=9001)
    ap.add_argument("--target", type=int, default=8000)
    ap.add_argument("--kbps", type=float, default=0, help="0 = không giới hạn")
    ap.add_argument("--delay", type=float, default=0, help="trễ một chiều (ms)")
    ap.add_argument("--jitter", type=float, default=0, help="trễ thêm ngẫu nhiên 0..N ms")
    ap.add_argument("--stall", type=lambda s: tuple(float(x) for x in s.split(":")), default=None, help="chu_kỳ:thời_lượng (s)")
    ap.add_argument("--cut", type=float, default=0)
    link = Link(ap.parse_args())
    srv = await asyncio.start_server(link.handle, "127.0.0.1", link.a.listen, limit=CHUNK)
    print(f"127.0.0.1:{link.a.listen} -> 127.0.0.1:{link.a.target} {vars(link.a)}", flush=True)
    async with srv:
        await asyncio.gather(srv.serve_forever(), link.cutter())


if __name__ == "__main__":
    asyncio.run(main())
