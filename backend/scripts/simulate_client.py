"""Thí sinh giả lập: phát hai file video (hoặc webcam) như webcam + điện thoại thật qua WebSocket.

Dùng để kiểm thử end-to-end, demo khi không có điện thoại, và đo độ trễ cảnh báo trực tuyến.

    python scripts/simulate_client.py --user sv01 --password 123456 --exam 1 \
        --main data/eval/s01/main.mp4 --side data/eval/s01/side.mp4 [--side-offset 0.0] [--submit]
    python scripts/simulate_client.py --user sv02 --main 0          # webcam số 0
"""
from __future__ import annotations

import argparse
import json
import ssl
import statistics
import sys
import threading
import time
from pathlib import Path

import cv2
import httpx
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.streaming.frames import build_packet  # noqa: E402

SSL = ssl.create_default_context()
SSL.check_hostname = False
SSL.verify_mode = ssl.CERT_NONE


def open_source(src: str):
    cap = cv2.VideoCapture(int(src) if src.isdigit() else src)
    if not cap.isOpened():
        sys.exit(f"Không mở được nguồn video: {src}")
    return cap


def clock_offset(ws) -> float:
    samples = []
    for _ in range(8):
        t0 = time.time() * 1000
        ws.send(json.dumps({"type": "ping", "t0": t0}))
        while True:
            m = json.loads(ws.recv())
            if m.get("type") == "pong":
                break
        t1 = time.time() * 1000
        samples.append((t1 - t0, m["ts"] - (t0 + t1) / 2))
    samples.sort()
    return statistics.median(o for _, o in samples[: len(samples) // 2]) / 1000.0


def stream(url: str, src: str, fps: float, stop: threading.Event, start_delay: float, loop: bool, label: str):
    cap = open_source(src)
    vfps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    is_file = not src.isdigit()
    with connect(url, ssl=SSL, max_size=None, open_timeout=10) as ws:
        print(f"[{label}] đã kết nối")
        off = clock_offset(ws)
        if start_delay > 0:
            time.sleep(start_delay)
        t_start, seq = time.time(), 0
        while not stop.is_set():
            target = time.time() - t_start
            if is_file:  # bám theo thời gian thực của video
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(target * vfps))
            ok, img = cap.read()
            if not ok:
                if loop and is_file:
                    t_start = time.time()
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    continue
                break
            h, w = img.shape[:2]
            if w > 640:
                img = cv2.resize(img, (640, int(h * 640 / w)))
            jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])[1].tobytes()
            ws.send(build_packet(seq, time.time() + off, jpg, img.shape[1], img.shape[0]))
            seq += 1
            time.sleep(max(0.0, (seq / fps) - (time.time() - t_start)))
    print(f"[{label}] dừng sau {seq} khung")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="https://localhost:8443")
    ap.add_argument("--user", required=True)
    ap.add_argument("--password", default="123456")
    ap.add_argument("--exam", type=int, default=1)
    ap.add_argument("--main", required=True, help="file video hoặc chỉ số webcam")
    ap.add_argument("--side", default=None)
    ap.add_argument("--side-offset", type=float, default=0.0, help="side bắt đầu sau main bao nhiêu giây")
    ap.add_argument("--fps", type=float, default=8.0)
    ap.add_argument("--duration", type=float, default=0, help="0 = tới hết video")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--submit", action="store_true")
    a = ap.parse_args()

    http = httpx.Client(base_url=a.server, verify=False, timeout=60)
    tok = http.post("/api/auth/login", json={"username": a.user, "password": a.password}).raise_for_status().json()["token"]
    http.headers["Authorization"] = f"Bearer {tok}"
    info = http.post(f"/api/me/exams/{a.exam}/attempt").raise_for_status().json()
    aid = info["attempt_id"]
    phone_token = info["phone_url"].split("t=")[-1]
    print(f"Lượt thi #{aid}")

    if not info["verified"]:
        cap = open_source(a.main)
        for _ in range(15):
            ok, img = cap.read()
        cap.release()
        r = http.post(f"/api/attempts/{aid}/verify-face", files={"file": ("f.jpg", cv2.imencode(".jpg", img)[1].tobytes(), "image/jpeg")}).json()
        print("Xác thực:", r)

    ws_base = a.server.replace("https://", "wss://").replace("http://", "ws://")
    stop = threading.Event()
    threads = [threading.Thread(target=stream, args=(f"{ws_base}/ws/cam/{aid}/main?token={tok}", a.main, a.fps, stop, 0, a.loop, "main"))]
    if a.side:
        threads.append(threading.Thread(target=stream, args=(f"{ws_base}/ws/cam/{aid}/side?token={phone_token}", a.side, a.fps, stop,
                                                             max(0.0, a.side_offset), a.loop, "side")))
    for t in threads:
        t.start()
    need = {"main"} | ({"side"} if a.side else set())
    for _ in range(60):  # chờ các camera kết nối xong
        cams = http.get(f"/api/attempts/{aid}/info").json()["cameras"]
        if all(cams.get(c) for c in need):
            break
        time.sleep(0.5)
    r = http.post(f"/api/attempts/{aid}/start")
    print("Bắt đầu:", r.status_code, r.json().get("status", r.text))
    try:
        if a.duration:
            time.sleep(a.duration)
        else:
            threads[0].join()
    except KeyboardInterrupt:
        pass
    stop.set()
    for t in threads:
        t.join(3)
    if a.submit:
        print("Nộp bài:", http.post(f"/api/attempts/{aid}/submit").json())


if __name__ == "__main__":
    main()
