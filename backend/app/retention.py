"""Tự xoá bằng chứng cũ (ảnh, clip, khung thô) sau `PROCTOR_EVIDENCE_RETENTION_DAYS` ngày.

Bản ghi sự kiện (Event) vẫn giữ để thống kê; chỉ đặt `evidence_image` / `evidence_clip` / `evidence_audio` về null.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import or_

from .config import Settings, get_settings
from .db import SessionLocal

log = logging.getLogger(__name__)


@dataclass
class PurgeResult:
    files: int = 0
    dirs: int = 0
    events: int = 0


def _purge_tree(root: Path, cutoff: float, res: PurgeResult) -> None:
    if not root.exists():
        return
    # Duyệt từ sâu ra nông để xoá thư mục rỗng sau khi xoá file
    for p in sorted(root.rglob("*"), key=lambda x: len(x.parts), reverse=True):
        try:
            if p.is_file():
                if p.stat().st_mtime < cutoff:
                    p.unlink()
                    res.files += 1
            elif p.is_dir() and not any(p.iterdir()) and p.stat().st_mtime < cutoff:
                p.rmdir()
                res.dirs += 1
        except OSError:
            log.warning("Không xoá được %s", p)


def purge_old_evidence(s: Settings | None = None, now: float | None = None) -> PurgeResult:
    """Xoá file bằng chứng có mtime cũ hơn ngưỡng và gỡ tham chiếu trong bảng events."""
    from .models import Event  # noqa: PLC0415

    s = s or get_settings()
    now = time.time() if now is None else now
    cutoff = now - s.evidence_retention_days * 86400.0
    res = PurgeResult()
    for root in (s.evidence_dir, s.recordings_dir):
        _purge_tree(root, cutoff, res)
    with SessionLocal() as db:
        q = db.query(Event).filter(
            Event.alert_ts < cutoff,
            or_(Event.evidence_image.isnot(None), Event.evidence_clip.isnot(None),
                Event.evidence_audio.isnot(None)),
        )
        for ev in q:
            ev.evidence_image = None
            ev.evidence_clip = None
            ev.evidence_audio = None
            res.events += 1
        db.commit()
    if res.files or res.events:
        log.info("Xoá bằng chứng > %.0f ngày: %d file, %d thư mục, %d sự kiện",
                 s.evidence_retention_days, res.files, res.dirs, res.events)
    return res


async def retention_loop(s: Settings | None = None) -> None:
    """Tác vụ nền: chạy ngay khi khởi động rồi lặp lại mỗi `retention_interval_s` giây."""
    s = s or get_settings()
    while True:
        try:
            await asyncio.to_thread(purge_old_evidence, s)
        except Exception:
            log.exception("Tác vụ xoá bằng chứng lỗi")
        await asyncio.sleep(s.retention_interval_s)
