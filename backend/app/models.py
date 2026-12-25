"""Mô hình dữ liệu (SQLAlchemy 2.0)."""
from __future__ import annotations

import enum
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Role(str, enum.Enum):
    candidate = "candidate"
    proctor = "proctor"


class AttemptStatus(str, enum.Enum):
    pending = "pending"            # chưa vào phòng
    checking = "checking"          # đang kiểm tra camera / xác thực
    in_progress = "in_progress"
    submitted = "submitted"


class EventStatus(str, enum.Enum):
    open = "open"
    confirmed = "confirmed"
    dismissed = "dismissed"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    full_name: Mapped[str] = mapped_column(String(128), default="")
    role: Mapped[Role] = mapped_column(Enum(Role), default=Role.candidate)
    # Vector đặc trưng khuôn mặt tham chiếu (SFace, 128 float32)
    face_embedding: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    face_image: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Exam(Base):
    __tablename__ = "exams"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(256))
    description: Mapped[str] = mapped_column(Text, default="")
    duration_min: Mapped[int] = mapped_column(Integer, default=30)
    require_side_camera: Mapped[bool] = mapped_column(Boolean, default=True)
    record_raw: Mapped[bool] = mapped_column(Boolean, default=False)
    shuffle_questions: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Safe Exam Browser: Config Key (hex 64 ký tự) và mật khẩu thoát SEB (tuỳ chọn)
    seb_config_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    seb_quit_password: Mapped[str | None] = mapped_column(String(128), nullable=True)

    questions: Mapped[list[Question]] = relationship(
        back_populates="exam", cascade="all, delete-orphan", order_by="Question.order"
    )
    candidates: Mapped[list[ExamCandidate]] = relationship(
        back_populates="exam", cascade="all, delete-orphan"
    )


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    order: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(Text)
    options: Mapped[list[str]] = mapped_column(JSON, default=list)
    correct_index: Mapped[int] = mapped_column(Integer, default=0)

    exam: Mapped[Exam] = relationship(back_populates="questions")


class ExamCandidate(Base):
    __tablename__ = "exam_candidates"
    __table_args__ = (UniqueConstraint("exam_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))

    exam: Mapped[Exam] = relationship(back_populates="candidates")
    user: Mapped[User] = relationship()


class Attempt(Base):
    __tablename__ = "attempts"
    __table_args__ = (UniqueConstraint("exam_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[AttemptStatus] = mapped_column(Enum(AttemptStatus), default=AttemptStatus.pending)
    phone_token: Mapped[str] = mapped_column(String(64), index=True)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    verify_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    # KHÔNG CÒN DÙNG (đã bỏ đường "mép bàn"). Giữ cột chỉ để tương thích: CSDL đang chạy có cột này
    # NOT NULL và không có server default, bỏ khỏi model thì INSERT lượt thi mới sẽ lỗi.
    desk_line: Mapped[float] = mapped_column(Float, default=0.62)
    question_order: Mapped[list[int]] = mapped_column(JSON, default=list)
    # Thời điểm thí sinh đồng ý cho ghi hình/xử lý dữ liệu (bắt buộc trước khi bắt đầu)
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_score: Mapped[float] = mapped_column(Float, default=0.0)
    # Tạm dừng (giám thị bấm, mất camera/micro, ồn — xem streaming/pause.py): đang dừng từ `paused_at`; tổng thời
    # gian đã dừng (giây) được cộng vào hạn nộp; `pause_count` = số lần dừng vì mọi lý do, `noise_pause_count` =
    # riêng số lần vì ồn (lần thứ 4 trở đi chờ giám thị); `pause_reason` = lý do chính của lần đang dừng.
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paused_total_s: Mapped[float] = mapped_column(Float, default=0.0)
    pause_count: Mapped[int] = mapped_column(Integer, default=0)
    noise_pause_count: Mapped[int | None] = mapped_column(Integer, default=0)
    pause_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Hồ sơ hiệu chỉnh âm thanh do client đo: {"noise_db", "speech_db", ...}
    audio_profile: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Giám thị dừng (đình chỉ) bài thi: status vẫn là `submitted`, phân biệt bằng `terminated_at`.
    # `terminated_by` = users.id nhưng không khai báo khoá ngoại (hai khoá tới users làm `user` mơ hồ).
    terminated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    terminated_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    terminate_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)

    exam: Mapped[Exam] = relationship()
    user: Mapped[User] = relationship()
    answers: Mapped[list[Answer]] = relationship(cascade="all, delete-orphan")
    events: Mapped[list[Event]] = relationship(
        cascade="all, delete-orphan", order_by="Event.start_ts"
    )

    @property
    def terminated(self) -> bool:
        return self.terminated_at is not None


class Answer(Base):
    __tablename__ = "answers"
    __table_args__ = (UniqueConstraint("attempt_id", "question_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"))
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"))
    choice: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Event(Base):
    """Một sự kiện nghi vấn đã được risk engine phát cảnh báo."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(48), index=True)
    severity: Mapped[str] = mapped_column(String(16), default="medium")
    score: Mapped[float] = mapped_column(Float, default=0.0)
    start_ts: Mapped[float] = mapped_column(Float)   # epoch giây (đồng hồ server)
    end_ts: Mapped[float | None] = mapped_column(Float, nullable=True)
    alert_ts: Mapped[float] = mapped_column(Float)   # thời điểm phát cảnh báo
    cameras: Mapped[list[str]] = mapped_column(JSON, default=list)
    confirmed_multi_view: Mapped[bool] = mapped_column(Boolean, default=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    evidence_image: Mapped[str | None] = mapped_column(String(256), nullable=True)
    evidence_clip: Mapped[str | None] = mapped_column(String(256), nullable=True)
    evidence_audio: Mapped[str | None] = mapped_column(String(256), nullable=True)  # WAV PCM16 8 kHz
    status: Mapped[EventStatus] = mapped_column(Enum(EventStatus), default=EventStatus.open)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    review_note: Mapped[str] = mapped_column(Text, default="")
