from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginIn(BaseModel):
    username: str
    password: str


class RegisterIn(BaseModel):
    """Thí sinh tự đăng ký. Tên đăng nhập: 3–32 ký tự chữ thường, số, '.', '_', '-'."""
    username: str = Field(min_length=3, max_length=32, pattern=r"^[a-z0-9._-]+$")
    password: str = Field(min_length=6, max_length=128)
    full_name: str = Field(min_length=1, max_length=128)


class UserOut(ORM):
    id: int
    username: str
    full_name: str
    role: str
    has_face: bool = False


class TokenOut(BaseModel):
    token: str
    user: UserOut


class QuestionIn(BaseModel):
    text: str
    options: list[str] = Field(min_length=2)
    correct_index: int = 0


class QuestionOut(ORM):
    id: int
    order: int
    text: str
    options: list[str]
    correct_index: int


class QuestionPublic(ORM):
    id: int
    text: str
    options: list[str]


class ExamIn(BaseModel):
    title: str
    description: str = ""
    duration_min: int = Field(30, ge=1, le=600)
    require_side_camera: bool = True
    record_raw: bool = False
    shuffle_questions: bool = False
    # SEB: chỉ cập nhật khi trường có mặt trong body. Chuỗi rỗng/null = xoá (Config Key sẽ tự tính lại).
    seb_config_key: str | None = None
    seb_quit_password: str | None = Field(None, max_length=128)

    @field_validator("seb_config_key")
    @classmethod
    def _check_key(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        v = v.strip().lower()
        if len(v) != 64 or any(c not in "0123456789abcdef" for c in v):
            raise ValueError("Config Key phải là chuỗi hex 64 ký tự")
        return v


class ExamOut(ORM):
    id: int
    title: str
    description: str
    duration_min: int
    require_side_camera: bool
    record_raw: bool
    shuffle_questions: bool
    created_at: datetime
    n_questions: int = 0
    n_candidates: int = 0
    seb_config_key: str | None = None
    seb_quit_password_set: bool = False


class ExamDetail(ExamOut):
    questions: list[QuestionOut] = []
    candidate_ids: list[int] = []


class CandidateIn(BaseModel):
    """Giám thị tạo thí sinh: cùng quy tắc với RegisterIn nhưng họ tên có thể để trống."""
    username: str = Field(min_length=3, max_length=32, pattern=r"^[a-z0-9._-]+$")
    password: str = Field(min_length=6, max_length=128)
    full_name: str = Field("", max_length=128)


class CandidateUpdate(BaseModel):
    """Sửa họ tên; có `password` thì đặt lại mật khẩu. Tên đăng nhập không đổi được."""
    full_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    password: str | None = Field(None, min_length=6, max_length=128)


class CandidateOut(UserOut):
    created_at: datetime
    n_exams: int = 0            # số ca thi được xếp
    n_attempts: int = 0         # số lượt thi đã mở
    in_progress: bool = False   # có lượt thi đang làm bài


class EventOut(ORM):
    id: int
    attempt_id: int
    type: str
    label: str = ""
    severity: str
    score: float
    start_ts: float
    end_ts: float | None
    alert_ts: float
    cameras: list[str]
    confirmed_multi_view: bool
    details: dict
    evidence_image: str | None
    evidence_clip: str | None
    evidence_audio: str | None = None
    status: str
    review_note: str


class EventReview(BaseModel):
    status: str = Field(pattern="^(open|confirmed|dismissed)$")
    note: str = ""


class AttemptOut(ORM):
    id: int
    exam_id: int
    user_id: int
    username: str = ""
    full_name: str = ""
    status: str
    verified: bool
    verify_score: float | None
    consent_at: datetime | None = None
    started_at: datetime | None
    submitted_at: datetime | None
    score: float | None
    # Giám thị đã dừng bài thi (status vẫn là submitted)
    terminated: bool = False
    terminate_reason: str | None = None
    terminated_at: datetime | None = None
    risk_score: float
    paused: bool = False
    pause_reason: str | None = None     # xem streaming/pause.py
    pause_manual: bool = False          # chỉ giám thị mở lại được
    pause_count: int = 0
    paused_total_s: float = 0.0
    n_events: int = 0
    n_open_events: int = 0
    # Đèn tín hiệu cho giám thị (thay cho hiển thị điểm rủi ro): red = có cảnh báo mức cao chưa duyệt,
    # yellow = có cảnh báo khác chưa duyệt, green = không còn cảnh báo nào chưa duyệt
    alert_level: str = "green"


class AttemptDetail(AttemptOut):
    events: list[EventOut] = []
    exam_title: str = ""


class AnswerIn(BaseModel):
    question_id: int
    choice: int | None


class BrowserEventIn(BaseModel):
    type: str = Field(pattern="^(TAB_SWITCH|FULLSCREEN_EXIT)$")
    details: dict = {}


class TerminateIn(BaseModel):
    """Giám thị dừng hẳn bài thi: lý do không bắt buộc; nếu có sẽ hiện cho thí sinh."""
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None


class AudioProfileIn(BaseModel):
    """Hồ sơ âm thanh do client tự đo (dBFS). Giá trị ngoài khoảng hợp lý sẽ được server kẹp lại."""
    noise_db: float = Field(ge=-140, le=10)
    # Không bắt buộc: giao diện hiện chỉ đo tiếng ồn nền; thiếu thì server dùng mức giọng mặc định
    speech_db: float | None = Field(default=None, ge=-140, le=10)
