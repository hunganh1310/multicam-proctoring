"""Điểm vào FastAPI."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import get_settings
from .db import init_db
from .routers import auth, candidate, proctor, system, ws
from .streaming.service import service

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    from .seed import ensure_default_users

    ensure_default_users()
    service.start(asyncio.get_running_loop())
    yield
    service.shutdown()


app = FastAPI(title="Multi-camera Online Exam Proctoring", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

for r in (auth.router, proctor.router, candidate.router, system.router, ws.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    return {"ok": True, "models_ready": service.analyzer is not None}


# Phục vụ frontend đã build (single-page app) cùng origin với API -> một chứng chỉ HTTPS duy nhất.
_dist = get_settings().frontend_dist
if _dist.exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        f = _dist / full_path
        if full_path and f.is_file() and f.resolve().is_relative_to(_dist.resolve()):
            return FileResponse(f)
        return FileResponse(_dist / "index.html")
