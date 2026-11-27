"""Đọc dữ liệu thử nghiệm.

Hai định dạng thư mục được hỗ trợ:

A) Video tự quay (khuyến nghị cho bộ dữ liệu đánh giá)::

    scenario_01/
      main.mp4          # webcam chính diện
      side.mp4          # điện thoại (tùy chọn)
      meta.json         # {"side_offset_s": 0.0, "desk_line": 0.62, "note": "..."}
      labels.csv        # type,start,end   (giây, theo trục thời gian của main.mp4)

   side_offset_s: thời điểm (theo main.mp4) mà side.mp4 bắt đầu. Đồng bộ thủ công bằng
   một cái vỗ tay/đèn flash ở đầu video (xem tài liệu eval/README.md).

B) Bản ghi thô do hệ thống ghi (exam.record_raw = True)::

    attempt_3_20261201_101500/
      main.csv main/*.jpg  side.csv side/*.jpg   (+ labels.csv, meta.json tự thêm)

Cả hai được quy về: danh sách (ts tương đối, camera, ảnh) theo từng camera.
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np


@dataclass
class Label:
    type: str
    start: float
    end: float


@dataclass
class Scenario:
    name: str
    root: Path
    duration: float
    cameras: list[str]
    desk_line: float = 0.62
    labels: list[Label] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._sources: dict[str, _Source] = {}

    def source(self, cam: str) -> _Source:
        return self._sources[cam]


class _Source:
    def frame_at(self, t: float) -> tuple[float, np.ndarray] | None:  # pragma: no cover - interface
        raise NotImplementedError


class VideoSource(_Source):
    """Đọc tuần tự một file video; offset: thời điểm bắt đầu của video trên trục chung."""

    def __init__(self, path: Path, offset: float = 0.0) -> None:
        self.cap = cv2.VideoCapture(str(path))
        if not self.cap.isOpened():
            raise FileNotFoundError(path)
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        n = self.cap.get(cv2.CAP_PROP_FRAME_COUNT)
        self.duration = n / self.fps if n > 0 else 0.0
        self.offset = offset
        self._cur: tuple[float, np.ndarray] | None = None
        self._next_idx = 0

    def frame_at(self, t: float) -> tuple[float, np.ndarray] | None:
        local = t - self.offset
        if local < 0 or (self.duration and local > self.duration):
            return None
        target = int(local * self.fps)
        if target < self._next_idx - 1:  # tua lùi -> mở lại từ vị trí cần
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, target)
            self._next_idx = target
        while self._next_idx <= target:
            ok, img = self.cap.read()
            if not ok:
                return self._cur
            self._cur = (self._next_idx / self.fps + self.offset, img)
            self._next_idx += 1
        return self._cur


class RawSource(_Source):
    def __init__(self, root: Path, cam: str, t0: float) -> None:
        self.root = root
        rows = list(csv.DictReader(open(root / f"{cam}.csv", encoding="utf-8")))
        self.ts = np.array([float(r["ts"]) - t0 for r in rows])
        self.files = [r["file"] for r in rows]

    def frame_at(self, t: float) -> tuple[float, np.ndarray] | None:
        if not len(self.ts):
            return None
        i = int(np.searchsorted(self.ts, t))
        cands = [j for j in (i - 1, i) if 0 <= j < len(self.ts)]
        j = min(cands, key=lambda k: abs(self.ts[k] - t))
        if abs(self.ts[j] - t) > 0.5:
            return None
        img = cv2.imread(str(self.root / self.files[j]))
        return (float(self.ts[j]), img) if img is not None else None


def read_labels(path: Path) -> list[Label]:
    if not path.exists():
        return []
    out = []
    for r in csv.DictReader(open(path, encoding="utf-8-sig")):
        out.append(Label(r["type"].strip().upper(), float(r["start"]), float(r["end"])))
    return out


def load_scenario(root: Path) -> Scenario:
    root = Path(root)
    meta = json.loads((root / "meta.json").read_text(encoding="utf-8")) if (root / "meta.json").exists() else {}
    labels = read_labels(root / "labels.csv")
    sources: dict[str, _Source] = {}
    if (root / "main.mp4").exists() or (root / "main.avi").exists() or (root / "main.mov").exists():
        def vid(name):
            for ext in (".mp4", ".avi", ".mov", ".webm", ".mkv"):
                if (root / f"{name}{ext}").exists():
                    return root / f"{name}{ext}"
            return None
        sources["main"] = VideoSource(vid("main"))
        if vid("side"):
            sources["side"] = VideoSource(vid("side"), float(meta.get("side_offset_s", 0.0)))
        duration = max(getattr(s, "duration", 0) + getattr(s, "offset", 0) for s in sources.values())
        duration = min(duration, sources["main"].duration) if meta.get("clip_to_main", True) else duration
    elif (root / "main.csv").exists():
        t0 = min(float(next(csv.DictReader(open(root / f"{c}.csv", encoding="utf-8")))["ts"])
                 for c in ("main", "side") if (root / f"{c}.csv").exists())
        for c in ("main", "side"):
            if (root / f"{c}.csv").exists():
                sources[c] = RawSource(root, c, t0)
        duration = max(float(s.ts[-1]) for s in sources.values() if len(s.ts))
    else:
        raise FileNotFoundError(f"{root}: không thấy main.mp4 hoặc main.csv")
    sc = Scenario(root.name, root, duration, list(sources), float(meta.get("desk_line", 0.62)), labels, meta)
    sc._sources = sources
    return sc
