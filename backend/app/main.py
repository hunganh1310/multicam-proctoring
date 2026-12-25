"""Điểm vào FastAPI."""
from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import get_settings
from .db import init_db
from .retention import retention_loop
from .routers import auth, candidate, proctor, system, ws
from .streaming.service import service

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    from .seed import ensure_default_users

    # dev và production đều chỉ tạo 1 tài khoản giám thị (từ PROCTOR_ADMIN_USER/PASSWORD) nếu chưa có;
    # thí sinh demo chỉ do `python -m app.seed` tạo (bị chặn ở production).
    ensure_default_users()
    service.start(asyncio.get_running_loop())
    service.restore_active()
    retention = asyncio.create_task(retention_loop(settings))
    log.info("APP_ENV=%s, SEB_ENFORCE=%s, CORS=%s", settings.app_env, settings.seb_enforce, settings.cors_origin_list)
    yield
    retention.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await retention
    service.shutdown()


app = FastAPI(title="Multi-camera Online Exam Proctoring", version="1.1.0", lifespan=lifespan)
_origins = settings.cors_origin_list
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_methods=["*"],
    allow_headers=["*"],
    # Xác thực bằng header Bearer, không dùng cookie -> không cần allow_credentials
    allow_credentials=False,
    expose_headers=["Content-Disposition", "Retry-After", "X-SEB-Config-Key"],
    max_age=600,
)

for r in (auth.router, proctor.router, candidate.router, system.router, ws.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    return {"status": "ok", "ok": True, "models_ready": service.analyzer is not None}


# Phục vụ frontend đã build (single-page app) cùng origin với API -> một chứng chỉ HTTPS duy nhất.
_dist = settings.frontend_dist
if _dist.exists() and (_dist / "assets").exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        f = _dist / full_path
        if full_path and f.is_file() and f.resolve().is_relative_to(_dist.resolve()):
            return FileResponse(f)
        return FileResponse(_dist / "index.html")
