"""Thí sinh giả lập: phát hai file video (hoặc webcam) như webcam + điện thoại thật qua WebSocket.

Dùng để kiểm thử end-to-end, demo khi không có điện thoại, và đo độ trễ cảnh báo trực tuyến.

    python scripts/simulate_client.py --user sv01 --password 123456 --exam 1 \
        --main data/eval/s01/main.mp4 --side data/eval/s01/side.mp4 [--side-offset 0.0] [--submit]
    python scripts/simulate_client.py --user sv02 --main 0          # webcam số 0
    python scripts/simulate_client.py --user sv01 --main a.mp4 --seb-key <config_key>   # giả lập SEB
    python scripts/simulate_client.py --user sv01 --main a.mp4 --audio-synth            # âm thanh tổng hợp theo lịch
    python scripts/simulate_client.py --user sv01 --main a.mp4 --audio-synth "0-5:silence,5-8:loud,8-30:silence"
    python scripts/simulate_client.py --user sv01 --main a.mp4 --audio voice.wav        # âm thanh từ file WAV

Âm thanh (gói AUD1 μ-law 8 kHz, 1 gói = 1 mốc lưới) gửi chung WS camera chính. Nguồn theo thứ tự ưu tiên:
`--audio-synth` (lịch tính từ lúc bắt đầu làm bài; loại: silence | speech | speech_loud | loud),
`--audio <file.wav>` (đọc bằng `wave`), track âm thanh của video `--main` qua ffmpeg (nếu có trên PATH), cuối cùng
là im lặng tổng hợp (không có tiếng thì server tự tạm dừng bài thi vì MIC_LOST). `--no-audio`: không gửi gì, để thử MIC_LOST. Trước khi bắt đầu gửi `POST /api/attempts/{id}/audio-profile`.

Chụp theo LƯỚI THỜI GIAN của server (giống frontend): mốc k·P với P = 1000/capture_hz ms
(capture_hz lấy từ thông điệp `hello`, mặc định 5 Hz), hẹn giờ theo offset đồng hồ ước lượng.
Nếu khung trước gửi chậm làm lỡ mốc -> bỏ cả mốc đó (không dồn) để 2 camera vẫn cùng pha. Như frontend, quá
MAX_INFLIGHT khung chưa được server báo nhận (`ack`) thì cũng bỏ mốc. Thử mạng yếu: scripts/weak_network_proxy.py.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import shutil
import ssl
import statistics
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import cv2
import httpx
import numpy as np
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.audio import synth  # noqa: E402
from app.audio.analysis import rms_dbfs  # noqa: E402
from app.audio.buffer import SAMPLE_RATE, build_audio_packet  # noqa: E402
from app.streaming.frames import build_packet  # noqa: E402

MAX_INFLIGHT = 3    # số khung tối đa đang trên đường truyền (giống frontend/src/lib/streamer.ts)
WS_ENDED = 4409     # server đóng camera vì bài thi đã nộp / bị giám thị dừng
DEFAULT_SYNTH = "0-8:silence,8-11:loud,11-20:silence,20-26:speech,26-32:speech_loud,32-40:silence"

SSL = ssl.create_default_context()
SSL.check_hostname = False
SSL.verify_mode = ssl.CERT_NONE


def open_source(src: str):
    cap = cv2.VideoCapture(int(src) if src.isdigit() else src)
    if not cap.isOpened():
        sys.exit(f"Không mở được nguồn video: {src}")
    return cap


def recv_json(ws, want: str, timeout: float = 10.0) -> dict:
    """Đọc tới khi gặp thông điệp text có type = want (bỏ qua stats...)."""
    end = time.time() + timeout
    while True:
        m = ws.recv(timeout=max(0.1, end - time.time()))
        if isinstance(m, str):
            d = json.loads(m)
            if d.get("type") == want:
                return d


def clock_offset(ws, n: int = 8) -> float:
    """Ước lượng offset (giây) = đồng hồ server − đồng hồ client, kiểu NTP (trung vị nửa mẫu RTT nhỏ nhất)."""
    samples = []
    for _ in range(n):
        t0 = time.time() * 1000
        ws.send(json.dumps({"type": "ping", "t0": t0}))
        m = recv_json(ws, "pong")
        t1 = time.time() * 1000
        samples.append((t1 - t0, m["ts"] - (t0 + t1) / 2))
    samples.sort()
    return statistics.median(o for _, o in samples[: max(1, len(samples) // 2)]) / 1000.0


class AudioSource:
    """Nguồn âm thanh 8 kHz mono: lịch tổng hợp (theo thời gian từ lúc bắt đầu làm bài) hoặc mảng PCM."""

    def __init__(self, schedule: str | None = None, pcm: np.ndarray | None = None, loop: bool = False) -> None:
        self.pcm, self.loop = pcm, loop
        self.items: list[tuple[float, float, str]] = []
        if schedule:
            for part in schedule.split(","):
                rng, kind = part.strip().split(":")
                a, b = rng.split("-")
                self.items.append((float(a), float(b), kind.strip()))
        self.t_ref: float | None = None      # thời điểm (đồng hồ client) bắt đầu làm bài
        self.rng = np.random.default_rng(42)

    def kind_at(self, t: float) -> str:
        for a, b, k in self.items:
            if a <= t < b:
                return k
        return "silence"

    def chunk(self, t_client: float, n: int, t_video: float) -> np.ndarray:
        if self.pcm is not None:
            i = int(t_video * SAMPLE_RATE)
            if self.loop and len(self.pcm):
                i %= len(self.pcm)
            out = self.pcm[i:i + n]
            return np.pad(out, (0, n - len(out))) if len(out) < n else out
        t = (t_client - self.t_ref) if self.t_ref is not None else -1.0
        return synth.make(self.kind_at(t) if t >= 0 else "silence", n, t0=max(0.0, t), rng=self.rng)

    def profile(self) -> dict:
        """noise_db / speech_db "tự đo" như bước hiệu chỉnh của frontend."""
        if self.pcm is None:
            return {"noise_db": -65.0, "speech_db": -40.0}
        n = SAMPLE_RATE // 5
        dbs = [rms_dbfs(self.pcm[i:i + n]) for i in range(0, min(len(self.pcm), 30 * SAMPLE_RATE) - n, n)]
        if not dbs:
            return {"noise_db": -60.0, "speech_db": -30.0}
        return {"noise_db": float(np.percentile(dbs, 10)), "speech_db": float(np.percentile(dbs, 60))}


def load_wav(path: str) -> np.ndarray:
    """Đọc WAV PCM (8/16 bit, mono/stereo, tần số bất kỳ) -> int16 mono 8 kHz."""
    with wave.open(path, "rb") as w:
        ch, sw, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sw == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float64)
    elif sw == 1:
        x = (np.frombuffer(raw, np.uint8).astype(np.float64) - 128) * 256
    else:
        sys.exit(f"WAV {sw * 8} bit chưa hỗ trợ")
    x = x.reshape(-1, ch).mean(axis=1)
    if rate != SAMPLE_RATE:  # nội suy tuyến tính (đủ cho kiểm thử)
        t_new = np.arange(int(len(x) * SAMPLE_RATE / rate)) / SAMPLE_RATE
        x = np.interp(t_new, np.arange(len(x)) / rate, x)
    return np.clip(x, -32768, 32767).astype(np.int16)


def ffmpeg_audio(video: str) -> np.ndarray | None:
    """Trích track âm thanh của video bằng ffmpeg (nếu có trên PATH)."""
    exe = shutil.which("ffmpeg")
    if not exe or video.isdigit():
        return None
    try:
        out = subprocess.run([exe, "-v", "error", "-i", video, "-vn", "-f", "s16le", "-ac", "1", "-ar", str(SAMPLE_RATE), "-"],
                             capture_output=True, timeout=120, check=True).stdout
    except Exception as e:  # noqa: BLE001
        print("ffmpeg không trích được âm thanh:", e)
        return None
    return np.frombuffer(out, "<i2").copy() if out else None


def drain_messages(ws, label: str) -> int:
    """In các thông điệp server gửi thí sinh (pause/resume/warning/terminated) mà không chặn. Trả về seq lớn nhất
    server vừa báo nhận (-1 nếu không có)."""
    acked = -1
    while True:
        try:
            m = ws.recv(timeout=0)
        except TimeoutError:
            return acked
        if isinstance(m, str):
            d = json.loads(m)
            if d.get("type") == "ack":
                acked = max(acked, d["seq"])
            if d.get("type") in ("pause", "resume", "warning", "terminated"):
                print(f"[{label}] <- {d}")


def stream(url: str, src: str, hz_override: float | None, stop: threading.Event, start_delay: float, loop: bool,
           label: str, width: int, quality: int, audio: AudioSource | None = None):
    """Phát một camera; server đóng kết nối vì bài thi đã kết thúc (4409) thì dừng gọn cả hai camera."""
    with connect(url, ssl=SSL if url.startswith("wss") else None, max_size=None, open_timeout=10) as ws:
        try:
            _stream(ws, src, hz_override, stop, start_delay, loop, label, width, quality, audio)
        except ConnectionClosed as e:
            code = e.rcvd.code if e.rcvd else None
            if code != WS_ENDED:
                raise
            with contextlib.suppress(ConnectionClosed):
                drain_messages(ws, label)  # thông điệp `terminated` nhận được ngay trước khi đóng
            print(f"[{label}] server đóng kết nối ({code}): bài thi đã kết thúc")
            stop.set()


def _stream(ws, src: str, hz_override: float | None, stop: threading.Event, start_delay: float, loop: bool,
            label: str, width: int, quality: int, audio: AudioSource | None = None):
    cap = open_source(src)
    vfps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    is_file = not src.isdigit()
    hello = recv_json(ws, "hello")
    hz = hz_override or float(hello.get("capture_hz") or 5.0)
    period = 1.0 / hz
    off = clock_offset(ws)
    print(f"[{label}] đã kết nối, lưới {hz:g} Hz (P={period * 1000:.0f} ms), offset {off * 1000:+.1f} ms")
    if start_delay > 0:
        time.sleep(start_delay)
    t_start, seq, dropped, acked = time.time(), 0, 0, -1
    win_bytes, win_t0, last_stats = 0, time.time(), time.time()
    a_seq, a_last_k = 0, None
    n_per = int(round(SAMPLE_RATE * period))
    while not stop.is_set():
        # mốc kế tiếp theo đồng hồ server
        server_now = time.time() + off
        nxt = math.ceil(server_now / period) * period
        wait = nxt - off - time.time()
        if wait > 0:
            time.sleep(wait)
        if audio is not None:
            # mỗi mốc gửi gói âm thanh của chu kỳ vừa qua [nxt − P, nxt); bù các mốc bị lỡ (tối đa 5)
            k = int(round(nxt / period))
            first = k - 1 if a_last_k is None else max(a_last_k, k - 5)
            for kk in range(first, k):
                ts_srv = kk * period
                pcm = audio.chunk(ts_srv - off, n_per, ts_srv - off - t_start)
                ws.send(build_audio_packet(a_seq, ts_srv, pcm))
                a_seq += 1
            a_last_k = k
        acked = max(acked, drain_messages(ws, label))
        late = (time.time() + off) - nxt
        jammed = bool(hello.get("ack")) and seq - 1 - acked >= MAX_INFLIGHT
        if late > period / 2 or jammed:      # lỡ mốc (khung trước gửi chậm) hoặc mạng nghẽn -> bỏ cả mốc
            dropped += 1
            continue
        t_cap = time.time()
        if is_file:  # bám theo thời gian thực của video
            cap.set(cv2.CAP_PROP_POS_FRAMES, int((t_cap - t_start) * vfps))
        ok, img = cap.read()
        if not ok:
            if loop and is_file:
                t_start = time.time()
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                continue
            break
        h, w = img.shape[:2]
        if w > width:
            img = cv2.resize(img, (width, int(h * width / w)))
        jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])[1].tobytes()
        # ts = thời điểm chụp thực theo đồng hồ server
        ws.send(build_packet(seq, t_cap + off, jpg, img.shape[1], img.shape[0]))
        seq += 1
        win_bytes += len(jpg)
        now = time.time()
        if now - last_stats >= 2.0:
            kbps = win_bytes * 8 / 1000.0 / max(1e-3, now - win_t0)
            ws.send(json.dumps({"type": "stats_client", "tier": f"{width}x{quality / 100:.2f}",
                                "dropped": dropped, "kbps": round(kbps, 1)}))
            win_bytes, win_t0, last_stats = 0, now, now
    print(f"[{label}] dừng sau {seq} khung, bỏ {dropped} mốc" + (f", {a_seq} gói âm thanh" if audio else ""))


def seb_hook(key: str):
    """Thêm header X-SafeExamBrowser-ConfigKeyHash = sha256(url + key) cho mỗi yêu cầu (giống SEB)."""
    def hook(request: httpx.Request) -> None:
        url = str(request.url).split("#", 1)[0]
        request.headers["X-SafeExamBrowser-ConfigKeyHash"] = hashlib.sha256((url + key.lower()).encode()).hexdigest()
    return hook


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="https://localhost:8443")
    ap.add_argument("--user", required=True)
    ap.add_argument("--password", default="123456")
    ap.add_argument("--exam", type=int, default=1)
    ap.add_argument("--main", required=True, help="file video hoặc chỉ số webcam")
    ap.add_argument("--side", default=None)
    ap.add_argument("--side-usb", action="store_true", help="camera phụ kiểu webcam USB (vé WS) thay vì điện thoại (phone token)")
    ap.add_argument("--side-offset", type=float, default=0.0, help="side bắt đầu sau main bao nhiêu giây")
    ap.add_argument("--fps", type=float, default=None, help="ghi đè capture_hz của server (mặc định lấy từ hello, 5 Hz)")
    ap.add_argument("--width", type=int, default=512, help="chiều rộng ảnh gửi (bậc mặc định 512 px)")
    ap.add_argument("--quality", type=int, default=60, help="chất lượng JPEG 0-100 (bậc mặc định 0.6)")
    ap.add_argument("--seb-key", default=None, help="Config Key của ca thi để giả lập header SEB")
    ap.add_argument("--duration", type=float, default=0, help="0 = tới hết video")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--submit", action="store_true")
    ap.add_argument("--audio", default=None, help="file WAV làm nguồn âm thanh")
    ap.add_argument("--audio-synth", nargs="?", const=DEFAULT_SYNTH, default=None,
                    help=f"âm thanh tổng hợp theo lịch 'a-b:loại,...' (giây từ lúc bắt đầu), mặc định: {DEFAULT_SYNTH}")
    ap.add_argument("--no-audio", action="store_true", help="không gửi âm thanh (server sẽ tạm dừng vì MIC_LOST)")
    a = ap.parse_args()

    audio: AudioSource | None = None
    if not a.no_audio:
        if a.audio_synth:
            audio = AudioSource(schedule=a.audio_synth)
            print("Âm thanh: tổng hợp theo lịch", a.audio_synth)
        elif a.audio:
            audio = AudioSource(pcm=load_wav(a.audio), loop=a.loop)
            print(f"Âm thanh: {a.audio}")
        else:
            pcm = ffmpeg_audio(a.main)
            if pcm is not None and len(pcm):
                audio = AudioSource(pcm=pcm, loop=a.loop)
                print(f"Âm thanh: track của {a.main} (ffmpeg, {len(pcm) / SAMPLE_RATE:.1f} s)")
            else:
                audio = AudioSource()
                print("Âm thanh: im lặng tổng hợp (thiếu ffmpeg / video không có tiếng) – đổi bằng --audio hoặc --audio-synth")

    hooks = {"request": [seb_hook(a.seb_key)]} if a.seb_key else {}
    http = httpx.Client(base_url=a.server, verify=False, timeout=60, event_hooks=hooks)
    tok = http.post("/api/auth/login", json={"username": a.user, "password": a.password}).raise_for_status().json()["token"]
    http.headers["Authorization"] = f"Bearer {tok}"
    r = http.post(f"/api/me/exams/{a.exam}/attempt")
    if r.status_code == 403 and "SEB_REQUIRED" in r.text:
        sys.exit("Server yêu cầu SEB (SEB_REQUIRED) – chạy lại với --seb-key <Config Key của ca thi>")
    if r.status_code == 409:
        sys.exit("Bài thi đã bị giám thị dừng" if "TERMINATED" in r.text else f"Không vào được lượt thi: {r.text}")
    info = r.raise_for_status().json()
    aid = info["attempt_id"]
    phone_token = info["phone_url"].split("t=")[-1]
    print(f"Lượt thi #{aid}")

    if not info.get("consent_at"):
        r = http.post(f"/api/candidate/attempts/{aid}/consent")
        print("Đồng ý ghi hình:", r.status_code)

    if not info["verified"]:
        cap = open_source(a.main)
        for _ in range(15):
            ok, img = cap.read()
        cap.release()
        r = http.post(f"/api/attempts/{aid}/verify-face", files={"file": ("f.jpg", cv2.imencode(".jpg", img)[1].tobytes(), "image/jpeg")}).json()
        print("Xác thực:", r)

    ws_base = a.server.replace("https://", "wss://").replace("http://", "ws://")
    # Camera chính: vé WS dùng một lần (bắt buộc khi server bật SEB); server cũ không có -> dùng JWT
    r = http.post(f"/api/candidate/attempts/{aid}/ws-ticket")
    main_q = f"ticket={r.json()['ticket']}" if r.status_code == 200 else f"token={tok}"
    stop = threading.Event()
    args_common = (a.fps, stop)
    if audio is not None:
        r = http.post(f"/api/attempts/{aid}/audio-profile", json=audio.profile())
        print("Hồ sơ âm thanh:", r.status_code, r.json() if r.status_code == 200 else r.text)
    threads = [threading.Thread(target=stream, args=(f"{ws_base}/ws/cam/{aid}/main?{main_q}", a.main, *args_common, 0,
                                                     a.loop, "main", a.width, a.quality, audio))]
    if a.side:
        side_q = f"token={phone_token}"
        if a.side_usb:
            side_q = f"ticket={http.post(f'/api/candidate/attempts/{aid}/ws-ticket').raise_for_status().json()['ticket']}"
        threads.append(threading.Thread(target=stream, args=(f"{ws_base}/ws/cam/{aid}/side?{side_q}", a.side,
                                                             *args_common, max(0.0, a.side_offset), a.loop, "side",
                                                             a.width, a.quality)))
    for t in threads:
        t.start()
    need = {"main"} | ({"side"} if a.side else set())
    for _ in range(60):  # chờ các camera kết nối xong
        cams = http.get(f"/api/attempts/{aid}/info").json()["cameras"]
        if all(cams.get(c) for c in need):
            break
        time.sleep(0.5)
    r = http.post(f"/api/attempts/{aid}/start")
    if audio is not None:
        audio.t_ref = time.time()
    print("Bắt đầu:", r.status_code, r.json().get("status", r.text))
    try:
        t_end = time.time() + a.duration if a.duration else None
        last_line = None
        while threads[0].is_alive() and (t_end is None or time.time() < t_end):
            time.sleep(1.0)
            try:
                inf = http.get(f"/api/attempts/{aid}/info").json()
            except Exception:  # noqa: BLE001
                continue
            if inf.get("terminated"):
                print("Bài thi bị giám thị dừng, lý do:", inf.get("terminate_reason"))
                break
            line = (inf.get("paused"), inf.get("pause_count"))
            if line != last_line or int(time.time()) % 5 == 0:
                t_rel = time.time() - audio.t_ref if audio is not None and audio.t_ref else 0.0
                print(f"  t={t_rel:5.1f}s "
                      f"paused={inf.get('paused')} pause_count={inf.get('pause_count')} "
                      f"remaining_s={inf.get('remaining_s', 0):.1f}")
                last_line = line
    except KeyboardInterrupt:
        pass
    # Nộp bài trước khi đóng camera, để không sinh CAMERA_LOST giả ở cuối lượt
    if a.submit:
        print("Nộp bài:", http.post(f"/api/attempts/{aid}/submit").json())
    stop.set()
    for t in threads:
        t.join(3)


if __name__ == "__main__":
    main()
