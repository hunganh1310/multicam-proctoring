"""Tải các file mô hình từ nguồn chính thức (OpenCV Zoo, Google MediaPipe, Ultralytics) và xuất YOLO sang ONNX.

    python scripts/download_models.py

Đổi mô hình YOLO (PROCTOR_YOLO_MODEL): đặt file .pt vào thư mục mô hình rồi chạy lại để tạo file .onnx tương ứng.
"""
from __future__ import annotations

import os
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


def export_onnx(pt: Path) -> None:
    """Xuất YOLO sang ONNX (cùng trọng số, kích thước ảnh tuỳ ý) để chạy nhanh trên CPU bằng ONNX Runtime."""
    dst = pt.with_suffix(".onnx")
    if not pt.exists() or (dst.exists() and dst.stat().st_mtime >= pt.stat().st_mtime):
        print(f"[có sẵn] {dst.name}" if dst.exists() else f"[bỏ qua] không có {pt}")
        return
    os.environ.setdefault("YOLO_AUTOINSTALL", "False")  # không tự cài thêm gói ngoài requirements.txt
    from ultralytics import YOLO

    out = Path(YOLO(str(pt)).export(format="onnx", imgsz=480, dynamic=True, simplify=False, opset=17))
    if out.resolve() != dst.resolve():
        out.replace(dst)
    print(f"[xuất] {dst.name}: {dst.stat().st_size / 1e6:.1f} MB")


def main() -> None:
    s = get_settings()
    d = s.models_dir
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
    export_onnx(d / s.yolo_model)
    print("Xong. Thư mục mô hình:", d)


if __name__ == "__main__":
    main()
