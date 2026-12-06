from __future__ import annotations

from collections.abc import Iterator

import logging

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


_settings = get_settings()
engine = create_engine(
    _settings.db_url,
    connect_args={"check_same_thread": False},
    pool_pre_ping=True,
)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_conn, _):  # pragma: no cover - chỉ cấu hình
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Cột thêm sau phiên bản đầu: (bảng, cột, kiểu SQL). create_all không sửa bảng đã có nên cần ALTER.
_ADDED_COLUMNS: list[tuple[str, str, str]] = [
    ("exams", "seb_config_key", "VARCHAR(64)"),
    ("exams", "seb_quit_password", "VARCHAR(128)"),
    ("attempts", "consent_at", "DATETIME"),
    ("attempts", "paused_at", "DATETIME"),
    ("attempts", "paused_total_s", "FLOAT DEFAULT 0"),
    ("attempts", "pause_count", "INTEGER DEFAULT 0"),
    ("attempts", "audio_profile", "JSON"),
    ("events", "evidence_audio", "VARCHAR(256)"),
]


def migrate(bind=None) -> list[str]:
    """Migrate nhẹ cho SQLite cũ: thêm cột còn thiếu (ALTER TABLE ADD COLUMN). Trả về danh sách cột đã thêm."""
    bind = bind or engine
    added = []
    insp = inspect(bind)
    tables = set(insp.get_table_names())
    with bind.begin() as conn:
        for table, col, sqltype in _ADDED_COLUMNS:
            if table not in tables:
                continue
            have = {c["name"] for c in insp.get_columns(table)}
            if col not in have:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {sqltype}"))
                added.append(f"{table}.{col}")
    if added:
        logging.getLogger(__name__).info("Đã migrate DB, thêm cột: %s", ", ".join(added))
    return added


def init_db() -> None:
    from . import models  # noqa: F401  (đăng ký bảng)

    Base.metadata.create_all(engine)
    migrate()
