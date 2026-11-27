"""Cấu hình ứng dụng, đọc từ biến môi trường (tiền tố PROCTOR_) hoặc file .env."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PROCTOR_", env_file=".env", extra="ignore")

    # --- Chung ---
    secret_key: str = "change-me-in-production"
    token_ttl_hours: int = 12
    data_dir: Path = BACKEND_DIR / "data"
    models_dir: Path = BACKEND_DIR / "models"
    frontend_dist: Path = BACKEND_DIR.parent / "frontend" / "dist"

    # --- Mạng ---
    host: str = "0.0.0.0"
    port: int = 8443
    # URL công khai để điện thoại truy cập (ví dụ https://192.168.1.10:8443).
    # Bỏ trống -> tự phát hiện IP LAN.
    public_base_url: str | None = None
    # Khi chạy trong Docker, IP LAN của máy host (container không tự biết được).
    host_lan_ip: str | None = None

    # --- Thu nhận khung hình ---
    ring_seconds: float = 12.0          # độ dài ring buffer mỗi camera (giây)
    sync_tolerance_ms: float = 200.0    # sai lệch tối đa khi ghép khung hình 2 camera
    stale_ms: float = 2000.0            # camera coi như mất kết nối nếu không có khung mới

    # --- Pipeline ---
    pipeline_hz: float = 5.0            # tần suất vòng xử lý chính
    face_every: int = 1                 # chạy YuNet mỗi N vòng
    headpose_every: int = 1
    hands_every: int = 1
    yolo_every: int = 3
    verify_interval_s: float = 20.0     # xác thực khuôn mặt định kỳ
    verify_threshold: float = 0.363     # ngưỡng cosine của SFace (khuyến nghị OpenCV)
    yolo_model: str = "yolo11n.pt"
    yolo_conf: float = 0.35
    device: str = "cpu"                 # "cpu" hoặc "cuda:0"

    # --- Bằng chứng ---
    clip_before_s: float = 5.0
    clip_after_s: float = 3.0
    clip_fps: float = 5.0

    # --- Ghi dữ liệu thô phục vụ đánh giá ---
    record_raw_default: bool = False

    @property
    def db_url(self) -> str:
        return f"sqlite:///{(self.data_dir / 'proctor.db').as_posix()}"

    @property
    def evidence_dir(self) -> Path:
        return self.data_dir / "evidence"

    @property
    def recordings_dir(self) -> Path:
        return self.data_dir / "recordings"

    @property
    def faces_dir(self) -> Path:
        return self.data_dir / "faces"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    for d in (s.data_dir, s.evidence_dir, s.recordings_dir, s.faces_dir, s.models_dir):
        d.mkdir(parents=True, exist_ok=True)
    return s
