from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginIn(BaseModel):
    username: str
    password: str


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


class ExamDetail(ExamOut):
    questions: list[QuestionOut] = []
    candidate_ids: list[int] = []


class CandidateIn(BaseModel):
    username: str
    password: str
    full_name: str = ""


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
    desk_line: float
    started_at: datetime | None
    submitted_at: datetime | None
    score: float | None
    risk_score: float
    n_events: int = 0
    n_open_events: int = 0


class AttemptDetail(AttemptOut):
    events: list[EventOut] = []
    exam_title: str = ""


class AnswerIn(BaseModel):
    question_id: int
    choice: int | None


class BrowserEventIn(BaseModel):
    type: str = Field(pattern="^(TAB_SWITCH|FULLSCREEN_EXIT)$")
    details: dict = {}


class DeskLineIn(BaseModel):
    desk_line: float = Field(ge=0.1, le=0.95)
