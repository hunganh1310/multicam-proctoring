"""YOLO qua ONNX Runtime phải cho cùng kết quả với PyTorch; bỏ qua nếu chưa tải mô hình."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.config import BACKEND_DIR
from app.cv.objects import COCO_MAP, OnnxDetector, TorchDetector, class_map, default_threads

PT = BACKEND_DIR / "models" / "yolo11n.pt"


def test_class_map_for_coco_and_custom_models():
    assert class_map({0: "person", 67: "cell phone"}) is COCO_MAP
    assert set(COCO_MAP.values()) == {"person", "phone", "book"}
    assert class_map({0: "Person", 1: "phone", 2: "paper"}) == {0: "person", 1: "phone", 2: "paper"}
    assert 1 <= default_threads() <= 4


@pytest.mark.skipif(not PT.with_suffix(".onnx").exists(), reason="chưa chạy scripts/download_models.py")
@pytest.mark.parametrize("size", [(512, 384), (360, 640), (512, 288)])
def test_onnx_matches_torch(size):
    import ultralytics

    img = cv2.resize(cv2.imread(str(Path(ultralytics.__file__).parent / "assets" / "bus.jpg")), size)
    a, b = (sorted(((o.cls, o.conf, o.bbox) for o in d(img)), key=lambda x: -x[1])
            for d in (OnnxDetector(PT.with_suffix(".onnx"), 0.35, 480), TorchDetector(PT, 0.35, 480, "cpu")))
    assert len(a) == len(b) >= 2
    for x, y in zip(a, b):
        assert x[0] == y[0] == "person" and x[1] == pytest.approx(y[1], abs=0.03)
        assert np.allclose(x[2], y[2], atol=4)
