"""MediaPipe Face Landmarker (ước lượng tư thế đầu) và Hand Landmarker (điểm mốc bàn tay)."""
from __future__ import annotations

import math
import threading
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision

from .gaze import compute_gaze
from .types import Hand, HeadPose

FACE_TASK = "face_landmarker.task"
HAND_TASK = "hand_landmarker.task"

# Chỉ số điểm mốc trên lưới 478 điểm của Face Mesh
NOSE_TIP, UPPER_LIP, LOWER_LIP = 1, 13, 14
EAR_L, EAR_R = 234, 454  # vùng gò má sát tai trái / phải (theo ảnh)


def rotation_to_euler(R: np.ndarray) -> tuple[float, float, float]:
    """Ma trận quay 3x3 -> (yaw, pitch, roll) theo độ.

    Hệ tọa độ mô hình mặt chuẩn của MediaPipe: x sang phải, y lên trên, z hướng về camera
    (không gian metric kiểu OpenGL, camera nhìn theo -z; cột tịnh tiến có z < 0).
    Quy ước trả về: yaw > 0 = mặt quay sang phải ảnh, pitch > 0 = NGẨNG LÊN.

    Lưu ý: góc Euler atan2(R21, R22) dương khi trục nhìn của mặt (cột 3 của R) chúc
    xuống (thành phần y âm) – đã kiểm chứng trên ảnh: đầu cúi thì trán gần camera hơn cằm
    và mắt phải liếc lên để nhìn camera. Vì vậy đổi dấu để khớp quy ước "dương = ngẩng lên".
    """
    sy = math.hypot(R[0, 0], R[1, 0])
    if sy > 1e-6:
        pitch = math.atan2(R[2, 1], R[2, 2])
        yaw = math.atan2(-R[2, 0], sy)
        roll = math.atan2(R[1, 0], R[0, 0])
    else:  # suy biến
        pitch = math.atan2(-R[1, 2], R[1, 1])
        yaw = math.atan2(-R[2, 0], sy)
        roll = 0.0
    return math.degrees(yaw), -math.degrees(pitch), math.degrees(roll)


def _to_mp_image(img_bgr: np.ndarray) -> mp.Image:
    rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
    return mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))


class HeadPoseEstimator:
    def __init__(self, models_dir: Path, num_faces: int = 2, blendshapes: bool = True) -> None:
        # blendshapes: thêm ~52 hệ số biểu cảm (eyeLook*, eyeBlink*, jawOpen) cho gaze/miệng
        opts = vision.FaceLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(models_dir / FACE_TASK)),
            running_mode=vision.RunningMode.IMAGE,
            num_faces=num_faces,
            output_facial_transformation_matrixes=True,
            output_face_blendshapes=blendshapes,
        )
        self._lm = vision.FaceLandmarker.create_from_options(opts)
        self._lock = threading.Lock()

    def estimate(self, img: np.ndarray) -> list[HeadPose]:
        h, w = img.shape[:2]
        with self._lock:
            res = self._lm.detect(_to_mp_image(img))
        poses: list[HeadPose] = []
        for i, lms in enumerate(res.face_landmarks):
            M = np.asarray(res.facial_transformation_matrixes[i])
            yaw, pitch, roll = rotation_to_euler(M[:3, :3])

            def px(k: int) -> tuple[float, float]:
                return lms[k].x * w, lms[k].y * h

            mouth = ((lms[UPPER_LIP].x + lms[LOWER_LIP].x) / 2 * w, (lms[UPPER_LIP].y + lms[LOWER_LIP].y) / 2 * h)
            el, er = px(EAR_L), px(EAR_R)
            pts = np.array([[p.x * w, p.y * h] for p in lms], dtype=np.float32)
            bs = None
            if res.face_blendshapes and i < len(res.face_blendshapes):
                bs = {c.category_name: float(c.score) for c in res.face_blendshapes[i]}
            g = compute_gaze(pts, bs)
            poses.append(
                HeadPose(yaw, pitch, roll, px(NOSE_TIP), mouth, el, er, math.dist(el, er),
                         g.x, g.y, g.eyes_closed, g.blink, g.jaw_open)
            )
        poses.sort(key=lambda p: p.face_width, reverse=True)
        return poses


class HandDetector:
    def __init__(self, models_dir: Path, num_hands: int = 2) -> None:
        opts = vision.HandLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(models_dir / HAND_TASK)),
            running_mode=vision.RunningMode.IMAGE,
            num_hands=num_hands,
            min_hand_detection_confidence=0.4,
            min_hand_presence_confidence=0.4,
        )
        self._lm = vision.HandLandmarker.create_from_options(opts)
        self._lock = threading.Lock()

    def detect(self, img: np.ndarray) -> list[Hand]:
        h, w = img.shape[:2]
        with self._lock:
            res = self._lm.detect(_to_mp_image(img))
        hands: list[Hand] = []
        for i, lms in enumerate(res.hand_landmarks):
            pts = np.array([[p.x * w, p.y * h] for p in lms], dtype=np.float32)
            cat = res.handedness[i][0] if res.handedness and res.handedness[i] else None
            hands.append(Hand(cat.category_name if cat else "?", pts, float(cat.score) if cat else 0.0))
        return hands
