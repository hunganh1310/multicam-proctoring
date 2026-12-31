"""Cấu hình ứng dụng, đọc từ biến môi trường (tiền tố PROCTOR_) hoặc file .env.

Chế độ chạy do `APP_ENV` (hoặc `PROCTOR_APP_ENV`) quyết định: `dev` (mặc định) hoặc `production`.
Ở production, `PROCTOR_SECRET_KEY` và `PROCTOR_ADMIN_PASSWORD` là bắt buộc — thiếu thì không khởi động.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEV_SECRET_KEY = "change-me-in-production"
DEV_ADMIN_PASSWORD = "giamthi123"


class Settings(BaseSettings):
    # hide_input_in_errors: không in giá trị biến (secret) trong thông báo lỗi cấu hình
    model_config = SettingsConfigDict(env_prefix="PROCTOR_", env_file=".env", extra="ignore", hide_input_in_errors=True)

    # --- Chế độ chạy ---
    app_env: str = Field("dev", validation_alias=AliasChoices("APP_ENV", "PROCTOR_APP_ENV"))

    # --- Chung ---
    secret_key: str = DEV_SECRET_KEY
    token_ttl_hours: int = 12
    data_dir: Path = BACKEND_DIR / "data"
    # URL CSDL SQLAlchemy, vd postgresql+psycopg://proctor:matkhau@db:5432/proctor.
    # Bỏ trống -> SQLite tại data_dir/proctor.db (dev, test).
    database_url: str | None = None
    models_dir: Path = BACKEND_DIR / "models"
    frontend_dist: Path = BACKEND_DIR.parent / "frontend" / "dist"

    # --- Tài khoản giám thị khởi tạo ---
    admin_user: str = "giamthi"
    admin_password: str | None = None   # dev: giamthi123; production: bắt buộc

    # --- Mạng ---
    host: str = "0.0.0.0"
    port: int = 8443                    # production mặc định 8000 (HTTP sau reverse proxy)
    # URL công khai của frontend (link QR điện thoại + startURL của file .seb),
    # ví dụ https://<tên>.vercel.app. Bỏ trống -> tự phát hiện IP LAN.
    public_base_url: str | None = None
    # URL công khai của API (ví dụ https://13-250-1-2.sslip.io). Rỗng = cùng origin với frontend.
    api_public_url: str | None = None
    # Danh sách origin được phép gọi API (phân tách bằng dấu phẩy); "*" = mọi origin.
    cors_origins: str = "*"
    # Khi chạy trong Docker, IP LAN của máy host (container không tự biết được).
    host_lan_ip: str | None = None

    # --- Safe Exam Browser ---
    seb_enforce: bool = False           # bật: API thí sinh yêu cầu header Config Key hợp lệ
    ws_ticket_ttl_s: float = 60.0       # vé WebSocket camera chính

    # --- Thu nhận khung hình ---
    # Độ dài ring buffer mỗi camera (giây): đủ cho đoạn bằng chứng cộng thời gian chờ camera chậm (sync_max_wait_s)
    ring_seconds: float = 20.0
    capture_hz: float | None = None     # tần số lưới chụp phía client; bỏ trống = pipeline_hz
    # Sai lệch tối đa khi ghép khung 2 camera; bỏ trống = nửa chu kỳ lưới chụp (P/2).
    sync_tolerance_ms: float | None = None
    stale_ms: float = 2000.0            # camera coi như mất kết nối nếu không có khung mới
    # Một camera tới chậm hơn camera kia: chờ khung cùng mốc ít nhất / nhiều nhất bấy nhiêu giây rồi mới phân tích
    # thiếu góc (mức chờ tự tăng theo độ trễ đo được). Hai camera cùng tới thì không chờ.
    sync_wait_s: float = 0.5
    sync_max_wait_s: float = 6.0
    # Không nhận được khung nào quá mức này khi đang thi -> ghi sự kiện CAMERA_LOST
    camera_lost_event_s: float = 5.0

    # Webcam chính / camera phụ bắt buộc / micro mất tín hiệu liên tục quá mức này -> tự tạm dừng bài thi.
    # `device_lost_pause_s`: thiết bị bị rút / trang camera bị đóng; `network_lost_pause_s`: rớt mạng.
    device_lost_pause_s: float = 5.0
    network_lost_pause_s: float = 15.0

    # --- Pipeline ---
    pipeline_hz: float = 5.0            # tần suất vòng xử lý chính
    # Quá tải thì YOLO, tay và mặt ở camera phụ tự giãn gấp đôi (cv/analyzer.py::LoadGovernor)
    face_every: int = 1                 # chạy YuNet mỗi N vòng (webcam)
    face_side_every: int = 2            # như trên, camera phụ
    headpose_every: int = 1
    hands_every: int = 1                # chỉ camera phụ
    yolo_every: int = 3
    face_blendshapes: bool = True       # bật blendshapes của Face Landmarker (hướng nhìn mắt, miệng)
    verify_interval_s: float = 20.0     # xác thực khuôn mặt định kỳ
    verify_threshold: float = 0.363     # ngưỡng cosine của SFace (khuyến nghị OpenCV)
    yolo_model: str = "yolo11n.pt"
    yolo_conf: float = 0.35
    device: str = "cpu"                 # "cpu" hoặc "cuda:0"

    # --- Bằng chứng ---
    clip_before_s: float = 5.0
    clip_after_s: float = 3.0
    clip_fps: float = 5.0
    evidence_retention_days: float = 30.0   # tự xoá ảnh/clip/khung thô cũ hơn số ngày này
    retention_interval_s: float = 3600.0    # chu kỳ chạy tác vụ xoá

    # --- Đăng nhập ---
    login_max_failures: int = 5
    login_window_s: float = 300.0
    # Thí sinh tự đăng ký (PROCTOR_ALLOW_REGISTER=false để tắt); giới hạn số tài khoản tạo mới mỗi IP
    allow_register: bool = True
    register_max_per_ip: int = 30
    register_window_s: float = 3600.0

    # --- Ghi dữ liệu thô phục vụ đánh giá ---
    record_raw_default: bool = False

    @model_validator(mode="after")
    def _check_production(self) -> Settings:
        self.app_env = (self.app_env or "dev").strip().lower()
        if self.is_production:
            missing = []
            if not self.secret_key or self.secret_key == DEV_SECRET_KEY:
                missing.append("PROCTOR_SECRET_KEY")
            if not self.admin_password:
                missing.append("PROCTOR_ADMIN_PASSWORD")
            if missing:
                raise ValueError("APP_ENV=production nhưng thiếu biến bắt buộc: " + ", ".join(missing))
        elif not self.admin_password:
            self.admin_password = DEV_ADMIN_PASSWORD
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env in ("production", "prod")

    @property
    def effective_capture_hz(self) -> float:
        return float(self.capture_hz or self.pipeline_hz)

    @property
    def sync_tolerance_s(self) -> float:
        """Dung sai ghép khung: mặc định P/2 với P = 1/capture_hz."""
        if self.sync_tolerance_ms is not None:
            return self.sync_tolerance_ms / 1000.0
        return 0.5 / self.effective_capture_hz

    @property
    def cors_origin_list(self) -> list[str]:
        items = [o.strip().rstrip("/") for o in (self.cors_origins or "").split(",") if o.strip()]
        return items or ["*"]

    @property
    def db_url(self) -> str:
        if self.database_url:
            return self.database_url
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
