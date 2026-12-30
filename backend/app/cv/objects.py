"""Phát hiện người, điện thoại, sách/tài liệu bằng YOLO.

Chạy bằng ONNX Runtime (nhanh khoảng gấp đôi PyTorch trên CPU, cùng trọng số nên cùng kết quả). File .onnx do
`scripts/download_models.py` xuất từ file .pt. Chưa có file .onnx, hoặc chạy trên GPU (`device` khác "cpu"), thì dùng
Ultralytics + PyTorch.
"""
from __future__ import annotations

import ast
import logging
import os
import threading
from pathlib import Path

import cv2
import numpy as np

from .types import ObjDet

log = logging.getLogger(__name__)

# Chỉ số lớp COCO -> tên dùng trong hệ thống (các lớp khác bị bỏ).
# "remote" thường bị nhầm với điện thoại cầm tay nên gộp về "phone" với độ tin cậy giảm.
COCO_MAP = {0: "person", 67: "phone", 65: "phone", 73: "book"}
REMOTE, REMOTE_PENALTY = 65, 0.7
NMS_IOU = 0.7
STRIDE = 32


def class_map(names: dict[int, str]) -> dict[int, str]:
    """Chỉ số lớp của mô hình -> tên trong hệ thống. Mô hình tinh chỉnh có tên lớp riêng (person/phone/book...)."""
    if names.get(67) == "cell phone":
        return COCO_MAP
    return {i: str(n).lower().replace("cell phone", "phone") for i, n in names.items()}


def _to_objects(found, classes: dict[int, str]) -> list[ObjDet]:
    """[(cls, conf, (x1, y1, x2, y2))] của mô hình -> vật thể hệ thống quan tâm."""
    out = []
    for cls, conf, box in found:
        name = classes.get(int(cls))
        if name:
            if classes is COCO_MAP and int(cls) == REMOTE:
                conf *= REMOTE_PENALTY
            out.append(ObjDet(name, float(conf), tuple(float(v) for v in box)))
    return out


def default_threads() -> int:
    """Một nửa số CPU: hai luồng trên cùng một nhân vật lý (siêu phân luồng) không nhanh hơn mà tốn gấp đôi CPU."""
    try:
        n = len(os.sched_getaffinity(0))  # đúng với giới hạn cpuset của container
    except AttributeError:  # Windows
        n = os.cpu_count() or 2
    return min(4, max(1, n // 2))


class OnnxDetector:
    def __init__(self, path: Path, conf: float, imgsz: int, threads: int | None = None) -> None:
        import onnxruntime as ort

        so = ort.SessionOptions()
        so.intra_op_num_threads = threads or default_threads()
        so.add_session_config_entry("session.intra_op.allow_spinning", "0")  # không chiếm CPU khi chờ khung kế tiếp
        self._s = ort.InferenceSession(str(path), so, providers=["CPUExecutionProvider"])
        self._input = self._s.get_inputs()[0].name
        self.classes = class_map(ast.literal_eval(self._s.get_modelmeta().custom_metadata_map["names"]))
        self.conf, self.imgsz = conf, imgsz

    def __call__(self, img: np.ndarray) -> list[ObjDet]:
        h, w = img.shape[:2]
        r = self.imgsz / max(h, w)
        nw, nh = round(w * r), round(h * r)
        pw, ph = -nw % STRIDE, -nh % STRIDE   # đệm viền cho chia hết 32, giữ nguyên tỉ lệ ảnh
        left, top = pw // 2, ph // 2
        if (nw, nh) != (w, h):
            img = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
        img = cv2.copyMakeBorder(img, top, ph - top, left, pw - left, cv2.BORDER_CONSTANT, value=(114, 114, 114))
        blob = cv2.dnn.blobFromImage(img, 1 / 255.0, swapRB=True)
        pred = self._s.run(None, {self._input: blob})[0][0]   # (4 + số lớp, số ô): cx, cy, w, h, điểm từng lớp
        cls = pred[4:].argmax(axis=0)
        conf = pred[4:].max(axis=0)
        keep = np.flatnonzero((conf >= self.conf) & np.isin(cls, list(self.classes)))
        if not len(keep):
            return []
        cx, cy, bw, bh = pred[:4, keep]
        cls, conf = cls[keep], conf[keep]
        x1, y1 = cx - bw / 2, cy - bh / 2
        rects = np.stack([x1, y1, bw, bh], axis=1)
        idx = np.asarray(cv2.dnn.NMSBoxesBatched(rects.tolist(), conf.tolist(), cls.tolist(), self.conf, NMS_IOU)).reshape(-1)
        boxes = np.stack([x1 - left, y1 - top, x1 + bw - left, y1 + bh - top], axis=1) / r
        boxes[:, 0::2] = boxes[:, 0::2].clip(0, w)
        boxes[:, 1::2] = boxes[:, 1::2].clip(0, h)
        return _to_objects(((cls[i], conf[i], boxes[i]) for i in idx), self.classes)


class TorchDetector:
    def __init__(self, path: Path, conf: float, imgsz: int, device: str) -> None:
        from ultralytics import YOLO  # import chậm -> chỉ nạp khi cần

        self._model = YOLO(str(path))
        self.classes = class_map(dict(self._model.names))
        self._kw = dict(conf=conf, iou=NMS_IOU, verbose=False, device=device, imgsz=imgsz, classes=list(self.classes))

    def __call__(self, img: np.ndarray) -> list[ObjDet]:
        b = self._model.predict(img, **self._kw)[0].boxes
        return [] if b is None else _to_objects(zip(b.cls.tolist(), b.conf.tolist(), b.xyxy.tolist()), self.classes)


class ObjectDetector:
    def __init__(self, model_path: str | Path, conf: float = 0.35, device: str = "cpu", imgsz: int = 480) -> None:
        path = Path(model_path)
        onnx = path.with_suffix(".onnx")
        self._lock = threading.Lock()  # các lượt thi dùng chung mô hình; chạy lần lượt để không tranh CPU của nhau
        # Vừa đổi mô hình mà chưa xuất lại thì không dùng bản ONNX cũ: kết quả sẽ là của trọng số cũ
        stale = path.suffix != ".onnx" and path.exists() and onnx.exists() and path.stat().st_mtime > onnx.stat().st_mtime + 1
        if device == "cpu" and onnx.exists() and not stale:
            self._run = OnnxDetector(onnx, conf, imgsz)
        else:
            if device == "cpu":
                log.warning("Thiếu hoặc cũ %s: YOLO chạy bằng PyTorch, chậm hơn. Chạy scripts/download_models.py để tạo.", onnx.name)
            self._run = TorchDetector(path, conf, imgsz, device)

    @property
    def backend(self) -> str:
        return type(self._run).__name__

    def detect(self, img: np.ndarray) -> list[ObjDet]:
        with self._lock:
            return self._run(img)
