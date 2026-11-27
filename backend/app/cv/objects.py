"""Phát hiện người và vật thể cấm bằng Ultralytics YOLO."""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

from .types import ObjDet

# Chỉ số lớp COCO -> tên dùng trong hệ thống.
# "remote" thường bị nhầm với điện thoại cầm tay nên gộp về "phone" với độ tin cậy giảm.
COCO_MAP = {0: "person", 67: "phone", 65: "phone", 73: "book", 63: "laptop"}
REMOTE_PENALTY = 0.7


class ObjectDetector:
    def __init__(self, model_path: str | Path, conf: float = 0.35, device: str = "cpu", imgsz: int = 480) -> None:
        from ultralytics import YOLO  # import chậm -> chỉ nạp khi cần

        self._model = YOLO(str(model_path))
        self.conf = conf
        self.device = device
        self.imgsz = imgsz
        self._lock = threading.Lock()
        names = self._model.names
        # Mô hình tinh chỉnh (fine-tune) có thể có tên lớp riêng: phone/book/person...
        self._custom = not (isinstance(names, dict) and names.get(67) == "cell phone")
        self._names = names

    def detect(self, img: np.ndarray) -> list[ObjDet]:
        kwargs = dict(conf=self.conf, verbose=False, device=self.device, imgsz=self.imgsz)
        if not self._custom:
            kwargs["classes"] = list(COCO_MAP)
        with self._lock:
            res = self._model.predict(img, **kwargs)[0]
        out: list[ObjDet] = []
        if res.boxes is None:
            return out
        for box, cls, conf in zip(res.boxes.xyxy.tolist(), res.boxes.cls.tolist(), res.boxes.conf.tolist()):
            cls = int(cls)
            if self._custom:
                name = str(self._names[cls]).lower().replace("cell phone", "phone")
            else:
                name = COCO_MAP.get(cls)
                if cls == 65:
                    conf *= REMOTE_PENALTY
            if name:
                out.append(ObjDet(name, float(conf), tuple(float(v) for v in box)))
        return out
