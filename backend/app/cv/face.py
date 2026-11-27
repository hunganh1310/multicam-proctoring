"""Phát hiện (YuNet) và xác thực (SFace) khuôn mặt bằng OpenCV DNN."""
from __future__ import annotations

import threading
from pathlib import Path

import cv2
import numpy as np

from .types import FaceBox

YUNET_FILE = "face_detection_yunet_2023mar.onnx"
SFACE_FILE = "face_recognition_sface_2021dec.onnx"


class FaceAnalyzer:
    def __init__(self, models_dir: Path, score_threshold: float = 0.7) -> None:
        self._det = cv2.FaceDetectorYN.create(
            str(models_dir / YUNET_FILE), "", (320, 320), score_threshold, 0.3, 50
        )
        self._rec = cv2.FaceRecognizerSF.create(str(models_dir / SFACE_FILE), "")
        self._lock = threading.Lock()

    def detect(self, img: np.ndarray) -> list[FaceBox]:
        h, w = img.shape[:2]
        with self._lock:
            self._det.setInputSize((w, h))
            _, faces = self._det.detect(img)
        out: list[FaceBox] = []
        if faces is not None:
            for f in faces:
                x, y, fw, fh = f[:4]
                out.append(FaceBox((float(x), float(y), float(x + fw), float(y + fh)), float(f[14]), f.copy()))
        out.sort(key=lambda fb: (fb.bbox[2] - fb.bbox[0]) * (fb.bbox[3] - fb.bbox[1]), reverse=True)
        return out

    def embed(self, img: np.ndarray, face: FaceBox) -> np.ndarray:
        with self._lock:
            aligned = self._rec.alignCrop(img, face.raw)
            feat = self._rec.feature(aligned)
        return feat.astype(np.float32).reshape(-1)

    def similarity(self, a: np.ndarray, b: np.ndarray) -> float:
        with self._lock:
            return float(
                self._rec.match(a.reshape(1, -1), b.reshape(1, -1), cv2.FaceRecognizerSF_FR_COSINE)
            )

    def enroll(self, img: np.ndarray) -> tuple[np.ndarray | None, str]:
        """Trích vector tham chiếu từ ảnh đăng ký; yêu cầu đúng một khuôn mặt rõ."""
        faces = self.detect(img)
        if not faces:
            return None, "Không tìm thấy khuôn mặt"
        if len(faces) > 1 and faces[1].score > 0.8:
            return None, "Có nhiều hơn một khuôn mặt trong ảnh"
        return self.embed(img, faces[0]), "ok"
