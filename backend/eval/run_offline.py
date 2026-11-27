"""Phát lại một kịch bản qua đúng pipeline CV + risk engine của hệ thống.

Pipeline CV chỉ chạy MỘT lần trên cả hai camera; sau đó risk engine được chạy lại với
các cấu hình camera khác nhau (chỉ camera chính / cả hai) trên cùng chuỗi quan sát -> so
sánh 1 camera và 2 camera công bằng (cùng kết quả mô hình, chỉ khác phần kết hợp).

    python -m eval.run_offline data/eval/scenario_01 [--hz 5] [--out results/]
"""
from __future__ import annotations

import argparse
import json
import pickle
import sys
import threading
import time
from dataclasses import asdict, replace
from pathlib import Path

import cv2
import psutil

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import get_settings  # noqa: E402
from app.cv.analyzer import Analyzer, Schedule  # noqa: E402
from app.cv.types import CameraObservation  # noqa: E402
from app.risk.engine import RiskEngine  # noqa: E402
from app.streaming.frames import Frame  # noqa: E402
from app.streaming.sync import SyncedSet  # noqa: E402
from eval.dataset import Scenario, load_scenario  # noqa: E402

MODES = {"main": ("main",), "main+side": ("main", "side")}


class ResourceSampler(threading.Thread):
    def __init__(self, interval: float = 0.5) -> None:
        super().__init__(daemon=True)
        self.proc = psutil.Process()
        self.interval = interval
        self.cpu: list[float] = []
        self.rss: list[float] = []
        self._halt = threading.Event()
        self.proc.cpu_percent(None)

    def run(self) -> None:
        while not self._halt.wait(self.interval):
            self.cpu.append(self.proc.cpu_percent(None) / psutil.cpu_count())
            self.rss.append(self.proc.memory_info().rss / 1e6)

    def stop(self) -> dict:
        self._halt.set()
        self.join(1)
        if not self.cpu:
            return {}
        return {"cpu_mean_pct": sum(self.cpu) / len(self.cpu), "cpu_max_pct": max(self.cpu),
                "ram_mean_mb": sum(self.rss) / len(self.rss), "ram_max_mb": max(self.rss)}


def _encode(img, q=75) -> bytes:
    """Mô phỏng đúng đường truyền thật: client gửi JPEG 640px."""
    h, w = img.shape[:2]
    if w > 640:
        img = cv2.resize(img, (640, int(h * 640 / w)))
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()


def extract_observations(sc: Scenario, analyzer: Analyzer, hz: float, verbose: bool = True) -> tuple[list, dict]:
    """Chạy CV trên cả hai camera tại các thời điểm t = k/hz. Trả về [(t, {cam: obs})] và số liệu hiệu năng."""
    steps = int(sc.duration * hz)
    seq: list[tuple[float, dict[str, CameraObservation]]] = []
    prev: dict[str, CameraObservation] = {}
    sampler = ResourceSampler()
    sampler.start()
    t_wall = time.perf_counter()
    for k in range(steps):
        t = k / hz
        frames = {}
        for cam in sc.cameras:
            got = sc.source(cam).frame_at(t)
            if got is not None:
                ts, img = got
                frames[cam] = Frame(cam, k, ts, ts, _encode(img))
        synced = SyncedSet(t, {c: frames.get(c) for c in ("main", "side")}, {})
        obs = analyzer.analyze(synced, k, prev, cameras=("main", "side"), desk_line=sc.desk_line)
        # Lưu bản rút gọn (chỉ đặc trưng) để chạy lại risk engine; bản đầy đủ giữ làm `prev`
        # vì analyze() tái sử dụng kết quả của module không chạy ở vòng này.
        seq.append((t, {c: replace(o, hands=[], faces=[], objects=[]) for c, o in obs.items()}))
        prev = obs
        if verbose and k % max(1, int(hz * 10)) == 0:
            print(f"  {sc.name}: {t:6.1f}/{sc.duration:.1f}s", flush=True)
    wall = time.perf_counter() - t_wall
    perf = {"ticks": steps, "wall_s": wall, "pipeline_fps": steps / wall if wall else 0.0,
            "realtime_factor": sc.duration / wall if wall else 0.0,
            "modules": analyzer.timings.summary(), **sampler.stop()}
    return seq, perf


def run_engine(seq, cameras: tuple[str, ...]) -> list[dict]:
    eng = RiskEngine()
    for t, obs in seq:
        view = {c: (o if c in cameras else CameraObservation(c, t, available=False)) for c, o in obs.items()}
        eng.update(t, view)
    eng.flush()
    return [
        {k: v for k, v in asdict(a).items() if k in ("type", "severity", "start_ts", "alert_ts", "end_ts", "cameras", "multi_view", "tier", "score")}
        for a in eng.alerts
    ]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("scenarios", nargs="+", type=Path)
    ap.add_argument("--hz", type=float, default=None, help="tần suất xử lý (mặc định theo cấu hình)")
    ap.add_argument("--out", type=Path, default=ROOT / "eval" / "results")
    ap.add_argument("--reuse", action="store_true", help="dùng lại quan sát đã trích (obs.pkl) nếu có")
    args = ap.parse_args()
    s = get_settings()
    hz = args.hz or s.pipeline_hz
    analyzer = None
    args.out.mkdir(parents=True, exist_ok=True)
    for root in args.scenarios:
        sc = load_scenario(root)
        out = args.out / sc.name
        out.mkdir(exist_ok=True)
        cache = out / "obs.pkl"
        if args.reuse and cache.exists():
            seq, perf = pickle.loads(cache.read_bytes())
        else:
            if analyzer is None:
                analyzer = Analyzer.load(s.models_dir, s.yolo_model, s.yolo_conf, s.device,
                                         Schedule(s.face_every, s.headpose_every, s.hands_every, s.yolo_every))
            analyzer.timings.samples.clear()
            print(f"[{sc.name}] {sc.duration:.1f}s, camera: {sc.cameras}, {len(sc.labels)} nhãn")
            seq, perf = extract_observations(sc, analyzer, hz)
            cache.write_bytes(pickle.dumps((seq, perf)))
        result = {"scenario": sc.name, "duration": sc.duration, "hz": hz, "cameras": sc.cameras,
                  "labels": [asdict(lb) for lb in sc.labels], "perf": perf, "events": {}}
        for mode, cams in MODES.items():
            if all(c in sc.cameras for c in cams):
                result["events"][mode] = run_engine(seq, cams)
        (out / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        n = {m: len(v) for m, v in result["events"].items()}
        print(f"[{sc.name}] xong: {n}, pipeline {perf['pipeline_fps']:.1f} vòng/s -> {out / 'result.json'}")


if __name__ == "__main__":
    main()
