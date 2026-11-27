"""Tinh chỉnh (fine-tune) YOLO cho các lớp của bài toán giám sát thi: phone, book, person.

Bộ dữ liệu theo định dạng YOLO (Ultralytics). Có thể gán nhãn ảnh trích từ video thử nghiệm
bằng Label Studio / CVAT / Roboflow rồi xuất ra định dạng YOLO:

    datasets/proctor/
      images/{train,val}/*.jpg
      labels/{train,val}/*.txt
      data.yaml          # path, train, val, names: {0: person, 1: phone, 2: book}

Chạy:
    python scripts/train_yolo.py --data datasets/proctor/data.yaml --epochs 50 --device 0
Sau đó đặt PROCTOR_YOLO_MODEL=<đường dẫn best.pt> (ObjectDetector tự nhận tên lớp tùy chỉnh).

Trích khung hình từ video để gán nhãn:
    python scripts/train_yolo.py --extract data/eval --every 2.0 --out datasets/proctor/raw
"""
from __future__ import annotations

import argparse
from pathlib import Path

import cv2


def extract(src: Path, every: float, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    n = 0
    for vid in sorted(src.rglob("*.mp4")):
        cap = cv2.VideoCapture(str(vid))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30
        step, i = max(1, int(fps * every)), 0
        while True:
            ok, img = cap.read()
            if not ok:
                break
            if i % step == 0:
                cv2.imwrite(str(out / f"{vid.parent.name}_{vid.stem}_{i:06d}.jpg"), img)
                n += 1
            i += 1
    print(f"Đã trích {n} ảnh vào {out}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path)
    ap.add_argument("--base", default="yolo11n.pt")
    ap.add_argument("--epochs", type=int, default=50)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--extract", type=Path)
    ap.add_argument("--every", type=float, default=2.0)
    ap.add_argument("--out", type=Path, default=Path("datasets/proctor/raw"))
    a = ap.parse_args()
    if a.extract:
        extract(a.extract, a.every, a.out)
        return
    from ultralytics import YOLO

    model = YOLO(a.base)
    model.train(data=str(a.data), epochs=a.epochs, imgsz=a.imgsz, batch=a.batch, device=a.device,
                project="runs/proctor", name="finetune", patience=15)
    metrics = model.val()
    print("mAP50:", metrics.box.map50, "mAP50-95:", metrics.box.map)


if __name__ == "__main__":
    main()
