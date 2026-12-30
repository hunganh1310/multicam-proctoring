from __future__ import annotations

import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from ..auth import user_from_token
from ..config import get_settings
from ..db import SessionLocal
from ..models import Role
from ..streaming.service import service
from ..utils import public_base_url

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/system/info")
def info():
    s = get_settings()
    return {
        "public_base_url": public_base_url(),
        "api_public_url": s.api_public_url or "",
        "app_env": s.app_env,
        "seb_enforce": s.seb_enforce,
        "allow_register": s.allow_register,
        "capture_hz": s.effective_capture_hz,
        "evidence_retention_days": s.evidence_retention_days,
        "models_ready": service.analyzer is not None,
        "models_error": service.analyzer_error,
        "server_ts": time.time() * 1000.0,
        "active_attempts": list(service.processors),
    }


@router.get("/system/time")
def server_time():
    return {"ts": time.time() * 1000.0}


CA_CERT = Path(__file__).resolve().parents[2] / "certs" / "ca.cer"


@router.get("/system/ca.cer")
def local_ca():
    """CA nội bộ (chỉ chứng chỉ công khai, DER) để cài lên điện thoại ở chế độ LAN. Production dùng
    Let's Encrypt qua Caddy nên không phục vụ."""
    if get_settings().is_production or not CA_CERT.exists():
        raise HTTPException(404, "Không có CA nội bộ")
    return FileResponse(CA_CERT, media_type="application/x-x509-ca-cert", filename="proctoring-local-ca.cer")


def _safe_path(root: Path, rel: str) -> Path:
    p = (root / rel).resolve()
    if not p.is_relative_to(root.resolve()) or not p.exists():
        raise HTTPException(404, "Không tìm thấy")
    return p


def _require_proctor_token(token: str) -> None:
    """Kiểm tra token giám thị nhận qua query; session đóng ngay, không giữ trong lúc gửi file."""
    with SessionLocal() as db:
        if user_from_token(db, token).role != Role.proctor:
            raise HTTPException(403, "Chỉ dành cho giám thị")


@router.get("/files/evidence/{rel:path}")
def evidence_file(rel: str, token: str):
    """Ảnh/clip bằng chứng – thẻ <img> không gửi được header nên nhận token qua query."""
    _require_proctor_token(token)
    p = _safe_path(get_settings().evidence_dir, rel)
    if p.is_dir():
        p = p / "manifest.json"
    # Bằng chứng không đổi sau khi ghi: mở lại không phải tải lại
    return FileResponse(p, headers={"Cache-Control": "private, max-age=3600, immutable"})


@router.get("/files/faces/{name}")
def face_file(name: str, token: str):
    _require_proctor_token(token)
    return FileResponse(_safe_path(get_settings().faces_dir, name))
