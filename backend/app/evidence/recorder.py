"""Lưu ảnh và đoạn video bằng chứng quanh thời điểm cảnh báo, và ghi dữ liệu thô."""
from __future__ import annotations

import csv
import json
import logging
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from ..cv.types import CameraObservation
from ..streaming.frames import Frame, RingBuffer

log = logging.getLogger(__name__)

COLORS = {"face": (80, 220, 80), "person": (255, 180, 0), "phone": (0, 0, 255), "book": (0, 140, 255), "hand": (255, 0, 255)}


def annotate(img: np.ndarray, obs: CameraObservation | None, title: str = "", desk_line: float | None = None) -> np.ndarray:
    out = img.copy()
    h, w = out.shape[:2]
    if obs is not None and obs.available:
        for fb in obs.faces:
            x1, y1, x2, y2 = map(int, fb.bbox)
            cv2.rectangle(out, (x1, y1), (x2, y2), COLORS["face"], 2)
        for o in obs.objects:
            x1, y1, x2, y2 = map(int, o.bbox)
            c = COLORS.get(o.cls, (200, 200, 200))
            cv2.rectangle(out, (x1, y1), (x2, y2), c, 2)
            cv2.putText(out, f"{o.cls} {o.conf:.2f}", (x1, max(12, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, c, 1)
        for hd in obs.hands:
            for x, y in hd.points.astype(int):
                cv2.circle(out, (int(x), int(y)), 2, COLORS["hand"], -1)
        if obs.pose is not None:
            cv2.putText(out, f"yaw {obs.pose.yaw:+.0f} pitch {obs.pose.pitch:+.0f}", (8, h - 10),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    if desk_line is not None:
        y = int(desk_line * h)
        cv2.line(out, (0, y), (w, y), (0, 255, 255), 1)
    if title:
        cv2.rectangle(out, (0, 0), (w, 22), (0, 0, 0), -1)
        cv2.putText(out, title, (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    return out


def compose(images: list[np.ndarray | None], height: int = 360) -> np.ndarray:
    tiles = []
    for im in images:
        if im is None:
            im = np.zeros((height, int(height * 4 / 3), 3), np.uint8)
            cv2.putText(im, "no signal", (20, height // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (120, 120, 120), 2)
        else:
            s = height / im.shape[0]
            im = cv2.resize(im, (int(im.shape[1] * s), height))
        tiles.append(im)
    return np.hstack(tiles)


class EvidenceRecorder:
    def __init__(self, root: Path, attempt_id: int, before: float, after: float, fps: float) -> None:
        self.dir = root / f"attempt_{attempt_id}"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.before, self.after, self.fps = before, after, fps
        self.root = root

    def rel(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()

    def snapshot(self, name: str, frames: dict[str, Frame | None], obs: dict[str, CameraObservation], desk_line: float) -> str:
        imgs = []
        for cam in ("main", "side"):
            f = frames.get(cam)
            if f is None:
                imgs.append(None)
                continue
            imgs.append(annotate(f.image, obs.get(cam), cam, desk_line if cam == "side" else None))
        path = self.dir / f"{name}.jpg"
        cv2.imwrite(str(path), compose(imgs), [cv2.IMWRITE_JPEG_QUALITY, 85])
        return self.rel(path)

    def schedule_clip(self, name: str, buffers: dict[str, RingBuffer], t_alert: float, start_ts: float,
                      done: callable) -> None:
        """Chờ đủ `after` giây rồi cắt đoạn [start-before, alert+after] từ ring buffer."""
        def job():
            time.sleep(self.after)
            try:
                rel = self.write_clip(name, buffers, min(start_ts, t_alert) - self.before, t_alert + self.after)
                done(rel)
            except Exception:  # pragma: no cover - không để lỗi I/O làm chết luồng
                log.exception("ghi clip thất bại")
        threading.Thread(target=job, daemon=True).start()

    def write_clip(self, name: str, buffers: dict[str, RingBuffer], t0: float, t1: float) -> str | None:
        clip_dir = self.dir / name
        clip_dir.mkdir(exist_ok=True)
        cams = list(buffers)
        frames_by_cam = {c: buffers[c].between(t0, t1) for c in cams}
        if not any(frames_by_cam.values()):
            return None
        step = 1.0 / self.fps
        manifest = []
        t, i = t0, 0
        writer = None
        while t <= t1:
            imgs = []
            for c in cams:
                lst = frames_by_cam[c]
                best = min(lst, key=lambda f: abs(f.ts - t)) if lst else None
                imgs.append(best.image if best is not None and abs(best.ts - t) < 0.5 else None)
            if any(im is not None for im in imgs):
                frame = compose(imgs, 300)
                cv2.putText(frame, time.strftime("%H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 10)}",
                            (8, frame.shape[0] - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
                fn = f"{i:04d}.jpg"
                cv2.imwrite(str(clip_dir / fn), frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
                manifest.append({"file": fn, "ts": t})
                if writer is None:
                    writer = cv2.VideoWriter(str(clip_dir / "clip.mp4"), cv2.VideoWriter_fourcc(*"mp4v"),
                                             self.fps, (frame.shape[1], frame.shape[0]))
                if writer.isOpened() and (frame.shape[1], frame.shape[0]) == (int(writer.get(3)), int(writer.get(4))):
                    writer.write(frame)
                i += 1
            t += step
        if writer is not None:
            writer.release()
        (clip_dir / "manifest.json").write_text(json.dumps({"fps": self.fps, "frames": manifest}))
        return self.rel(clip_dir)


class RawRecorder:
    """Ghi toàn bộ khung hình nhận được (JPEG + chỉ mục CSV) để phát lại và đánh giá offline."""

    def __init__(self, root: Path, attempt_id: int) -> None:
        self.dir = root / f"attempt_{attempt_id}_{time.strftime('%Y%m%d_%H%M%S')}"
        self._lock = threading.Lock()
        self._files: dict[str, object] = {}
        self._writers: dict[str, csv.writer] = {}

    def write(self, f: Frame) -> None:
        with self._lock:
            if f.camera not in self._writers:
                d = self.dir / f.camera
                d.mkdir(parents=True, exist_ok=True)
                fh = open(self.dir / f"{f.camera}.csv", "a", newline="")
                self._files[f.camera] = fh
                w = csv.writer(fh)
                w.writerow(["seq", "ts", "recv_ts", "file"])
                self._writers[f.camera] = w
            fn = f"{f.camera}/{f.seq:07d}.jpg"
            (self.dir / fn).write_bytes(f.jpeg)
            self._writers[f.camera].writerow([f.seq, f"{f.ts:.4f}", f"{f.recv_ts:.4f}", fn])

    def close(self) -> None:
        with self._lock:
            for fh in self._files.values():
                fh.close()
            self._files.clear()
            self._writers.clear()
