"""Tải các file mô hình từ nguồn chính thức (OpenCV Zoo, Google MediaPipe, Ultralytics).

    python scripts/download_models.py
"""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import get_settings  # noqa: E402

MODELS = {
    "face_detection_yunet_2023mar.onnx":
        "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "face_recognition_sface_2021dec.onnx":
        "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
    "face_landmarker.task":
        "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
    "hand_landmarker.task":
        "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task",
    "yolo11n.pt":
        "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11n.pt",
}


def main() -> None:
    d = get_settings().models_dir
    d.mkdir(parents=True, exist_ok=True)
    for name, url in MODELS.items():
        dst = d / name
        if dst.exists() and dst.stat().st_size > 1000:
            print(f"[có sẵn] {name}")
            continue
        print(f"[tải] {name} <- {url}")
        tmp = dst.with_suffix(dst.suffix + ".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.replace(dst)
        print(f"   {dst.stat().st_size / 1e6:.1f} MB")
    print("Xong. Thư mục mô hình:", d)


if __name__ == "__main__":
    main()
