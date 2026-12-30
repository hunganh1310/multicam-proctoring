"""Test API (không chạy lifespan -> không nạp mô hình CV). DB nằm trong thư mục tạm (conftest)."""
import asyncio
import json
import os
import plistlib
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from app import seb
from app.auth import hash_password
from app.config import Settings, get_settings
from app.db import SessionLocal, init_db, migrate
from app.main import app
from app.models import Answer, Attempt, AttemptStatus, Event, Exam, ExamCandidate, Question, Role, User, utcnow
from app.ratelimit import LoginLimiter
from app.retention import purge_old_evidence


@pytest.fixture(scope="module")
def client():
    from app.streaming.service import service

    # Test chạy lifespan không cần mô hình CV; nạp nhiều lần còn làm MediaPipe treo lúc pytest dọn dẹp
    service._load_models = lambda: None
    init_db()
    with SessionLocal() as db:
        if not db.query(User).filter_by(username="t_proctor").first():
            p = User(username="t_proctor", password_hash=hash_password("pw"), role=Role.proctor)
            c = User(username="t_cand", password_hash=hash_password("pw"), role=Role.candidate)
            db.add_all([p, c])
            db.flush()
            e = Exam(title="T", created_by=p.id, require_side_camera=False)
            e.candidates.append(ExamCandidate(user_id=c.id))
            db.add(e)
            db.commit()
    return TestClient(app)


def login(client, u):
    r = client.post("/api/auth/login", json={"username": u, "password": "pw"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def exam_id():
    with SessionLocal() as db:
        return db.query(Exam).filter_by(title="T").first().id


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_login_rate_limit(client):
    for _ in range(5):
        assert client.post("/api/auth/login", json={"username": "t_proctor", "password": "sai"}).status_code == 401
    r = client.post("/api/auth/login", json={"username": "t_proctor", "password": "pw"})
    assert r.status_code == 429 and "Retry-After" in r.headers
    from app.routers.auth import limiter
    limiter.reset("testclient", "t_proctor")
    assert client.post("/api/auth/login", json={"username": "t_proctor", "password": "pw"}).status_code == 200


def test_limiter_window():
    lim = LoginLimiter(5, 300)
    for i in range(5):
        lim.fail("ip", "U", now=1000 + i)
    assert lim.retry_after("ip", "u", now=1010) > 0
    assert lim.retry_after("ip2", "u", now=1010) == 0
    assert lim.retry_after("ip", "u", now=1301) == 0  # mẫu đầu đã ra khỏi cửa sổ 5 phút


def test_consent_required_before_start(client):
    h = login(client, "t_cand")
    info = client.post(f"/api/me/exams/{exam_id()}/attempt", headers=h).json()
    assert info["consent_at"] is None and info["capture_hz"] == 5.0
    r = client.post(f"/api/attempts/{info['attempt_id']}/start", headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "CONSENT_REQUIRED"
    r = client.post(f"/api/candidate/attempts/{info['attempt_id']}/consent", headers=h)
    assert r.status_code == 200 and r.json()["consent_at"]
    r = client.post(f"/api/attempts/{info['attempt_id']}/start", headers=h)
    assert r.status_code == 400 and r.json()["detail"] != "CONSENT_REQUIRED"  # tiếp theo: chưa xác thực mặt


def test_seb_file_and_override(client):
    hp = login(client, "t_proctor")
    eid = exam_id()
    r = client.get(f"/api/exams/{eid}/seb", headers=hp)
    assert r.status_code == 200 and r.headers["content-disposition"].endswith('.seb"')
    cfg = plistlib.loads(r.content)
    key = r.headers["x-seb-config-key"]
    assert seb.config_key(cfg) == key
    assert client.get(f"/api/exams/{eid}", headers=hp).json()["seb_config_key"] == key
    # PUT không có trường SEB -> giữ nguyên key
    base = {"title": "T", "require_side_camera": False}
    assert client.put(f"/api/exams/{eid}", json=base, headers=hp).json()["seb_config_key"] == key
    # ghi đè thủ công; key sai định dạng -> 422
    assert client.put(f"/api/exams/{eid}", json={**base, "seb_config_key": "xyz"}, headers=hp).status_code == 422
    manual = "C" * 64
    assert client.put(f"/api/exams/{eid}", json={**base, "seb_config_key": manual}, headers=hp).json()["seb_config_key"] == manual.lower()


def test_seb_enforced(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "seb_enforce", True)
    h = login(client, "t_cand")
    eid = exam_id()
    path = f"/api/me/exams/{eid}/attempt"
    r = client.post(path, headers=h)
    assert r.status_code == 403 and r.json()["detail"] == "SEB_REQUIRED"
    with SessionLocal() as db:
        key = db.get(Exam, eid).seb_config_key
    hk = {**h, seb.HEADER_CONFIG_KEY_HASH: seb.config_key_hash(f"http://testserver{path}", key)}
    r = client.post(path, headers=hk)
    assert r.status_code == 200, r.text
    aid = r.json()["attempt_id"]
    # vé WS cũng phải qua SEB
    tpath = f"/api/candidate/attempts/{aid}/ws-ticket"
    assert client.post(tpath, headers=h).status_code == 403
    r = client.post(tpath, headers={**h, seb.HEADER_CONFIG_KEY_HASH: seb.config_key_hash(f"http://testserver{tpath}", key)})
    assert r.status_code == 200 and r.json()["ticket"]
    # khi bắt buộc SEB, WS camera chính không nhận JWT, chỉ nhận vé (một lần)
    from app.routers.ws import _authorize_camera
    tok = h["Authorization"].split()[1]
    assert _authorize_camera(aid, "main", tok) is None
    assert _authorize_camera(aid, "main", "", r.json()["ticket"]) is not None
    assert _authorize_camera(aid, "main", "", r.json()["ticket"]) is None


def test_production_requires_secrets(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("PROCTOR_SECRET_KEY", raising=False)
    monkeypatch.delenv("PROCTOR_ADMIN_PASSWORD", raising=False)
    with pytest.raises(ValueError, match="PROCTOR_SECRET_KEY"):
        Settings(_env_file=None)
    monkeypatch.setenv("PROCTOR_SECRET_KEY", "x" * 32)
    monkeypatch.setenv("PROCTOR_ADMIN_PASSWORD", "y")
    monkeypatch.setenv("PROCTOR_CORS_ORIGINS", "https://a.vercel.app/, https://b.io")
    s = Settings(_env_file=None)
    assert s.is_production and s.cors_origin_list == ["https://a.vercel.app", "https://b.io"]
    assert abs(s.sync_tolerance_s - 0.1) < 1e-9 and s.effective_capture_hz == 5.0


def test_migrate_adds_missing_columns(tmp_path):
    eng = create_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE exams (id INTEGER PRIMARY KEY, title VARCHAR(256))"))
        c.execute(text("CREATE TABLE attempts (id INTEGER PRIMARY KEY, exam_id INTEGER)"))
    added = migrate(eng)
    assert set(added) == {"exams.seb_config_key", "exams.seb_quit_password", "attempts.consent_at",
                          "attempts.paused_at", "attempts.paused_total_s", "attempts.pause_count",
                          "attempts.audio_profile", "attempts.terminated_at", "attempts.terminated_by",
                          "attempts.terminate_reason", "attempts.pause_reason", "attempts.noise_pause_count"}  # bảng events không có trong DB cũ -> bỏ qua
    assert "consent_at" in {c["name"] for c in inspect(eng).get_columns("attempts")}
    assert migrate(eng) == []  # chạy lại không lỗi


# Bảng attempts của CSDL đang chạy: desk_line NOT NULL, không có server default
_OLD_ATTEMPTS_DDL = """
CREATE TABLE attempts (
    id INTEGER NOT NULL, exam_id INTEGER NOT NULL, user_id INTEGER NOT NULL, status VARCHAR(11) NOT NULL,
    phone_token VARCHAR(64) NOT NULL, verified BOOLEAN NOT NULL, verify_score FLOAT, desk_line FLOAT NOT NULL,
    question_order JSON NOT NULL, started_at DATETIME, submitted_at DATETIME, score FLOAT, risk_score FLOAT NOT NULL,
    consent_at DATETIME, paused_at DATETIME, paused_total_s FLOAT DEFAULT 0, pause_count INTEGER DEFAULT 0,
    audio_profile JSON, PRIMARY KEY (id), UNIQUE (exam_id, user_id))"""


def test_insert_attempt_into_old_table(tmp_path):
    """CSDL cũ: migrate thêm cột đình chỉ, dòng cũ coi như không bị đình chỉ, vẫn tạo được lượt thi mới."""
    eng = create_engine(f"sqlite:///{(tmp_path / 'old2.db').as_posix()}")
    with eng.begin() as c:
        c.execute(text(_OLD_ATTEMPTS_DDL))
        c.execute(text("INSERT INTO attempts (id, exam_id, user_id, status, phone_token, verified, desk_line, "
                       "question_order, risk_score) VALUES (1, 1, 1, 'submitted', 'a', 1, 0.5, '[]', 0)"))
    assert set(migrate(eng)) == {"attempts.terminated_at", "attempts.terminated_by", "attempts.terminate_reason",
                                 "attempts.pause_reason", "attempts.noise_pause_count"}
    with Session(eng) as db:
        assert db.get(Attempt, 1).terminated is False
        db.add(Attempt(exam_id=1, user_id=2, phone_token="b"))
        db.commit()
        a = db.query(Attempt).filter_by(user_id=2).one()
        assert a.terminated_at is None and a.terminated is False


def test_retention_purges_old_files(client):
    s = get_settings()
    d = s.evidence_dir / "attempt_999"
    d.mkdir(parents=True, exist_ok=True)
    old, new = d / "old.jpg", d / "new.jpg"
    old.write_bytes(b"x")
    new.write_bytes(b"x")
    t_old = time.time() - 40 * 86400
    os.utime(old, (t_old, t_old))
    with SessionLocal() as db:
        a = db.query(Attempt).first()
        db.add_all([
            Event(attempt_id=a.id, type="X", start_ts=t_old, alert_ts=t_old, evidence_image="attempt_999/old.jpg"),
            Event(attempt_id=a.id, type="Y", start_ts=time.time(), alert_ts=time.time(), evidence_image="attempt_999/new.jpg"),
        ])
        db.commit()
    res = purge_old_evidence(s)
    assert not old.exists() and new.exists() and res.files >= 1 and res.events == 1
    with SessionLocal() as db:
        assert db.query(Event).filter_by(type="X").one().evidence_image is None
        assert db.query(Event).filter_by(type="Y").one().evidence_image == "attempt_999/new.jpg"


# ---------------------------------------------------------------- âm thanh / tạm dừng
def _cand_attempt(client, h):
    return client.post(f"/api/me/exams/{exam_id()}/attempt", headers=h).json()["attempt_id"]


def test_audio_profile_clamped_and_saved(client):
    h = login(client, "t_cand")
    aid = _cand_attempt(client, h)
    r = client.post(f"/api/attempts/{aid}/audio-profile", json={"noise_db": -52.3, "speech_db": -37.9}, headers=h)
    assert r.status_code == 200 and r.json()["clamped"] is False and r.json()["loud_db"] == -20
    r = client.post(f"/api/attempts/{aid}/audio-profile", json={"noise_db": -3, "speech_db": 0}, headers=h)
    assert r.status_code == 200 and r.json()["clamped"] is True
    assert r.json()["noise_db"] == -35 and r.json()["speech_db"] == -20
    assert client.post(f"/api/attempts/{aid}/audio-profile", json={"noise_db": 50, "speech_db": 0},
                       headers=h).status_code == 422
    with SessionLocal() as db:
        prof = db.get(Attempt, aid).audio_profile
    assert prof["speech_db"] == -20 and prof["raw"]["noise_db"] == -3
    info = client.get(f"/api/attempts/{aid}/info", headers=h).json()
    assert info["audio_profile"]["calibrated"] is True and info["paused"] is False
    # giám thị không gọi được API thí sinh
    hp = login(client, "t_proctor")
    assert client.post(f"/api/attempts/{aid}/audio-profile", json={"noise_db": -50, "speech_db": -30},
                       headers=hp).status_code == 403


def test_paused_attempt_blocks_paper_and_proctor_resume(client):
    from datetime import datetime, timedelta, timezone

    from app.models import AttemptStatus
    from app.streaming.service import service

    h = login(client, "t_cand")
    hp = login(client, "t_proctor")
    aid = _cand_attempt(client, h)
    service.end_attempt(aid)  # sửa thẳng CSDL bên dưới -> như server vừa khởi động lại, chưa có bộ xử lý
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        a = db.get(Attempt, aid)
        a.status = AttemptStatus.in_progress
        a.started_at = now - timedelta(minutes=10)
        a.paused_total_s = 120.0
        a.paused_at = now - timedelta(seconds=30)
        a.pause_count = a.noise_pause_count = 4   # pause_reason null như dữ liệu cũ -> coi là do ồn
        db.commit()
        dur = db.get(Exam, a.exam_id).duration_min * 60
    info = client.get(f"/api/attempts/{aid}/info", headers=h).json()
    assert info["paused"] is True and info["pause_count"] == 4 and info["pause_manual"] is True and info["pause_reason"] == "LOUD_NOISE"
    # đã làm 10 phút − 120 s dừng trước − 30 s đang dừng = 450 s
    assert abs(info["remaining_s"] - (dur - 450)) < 3
    r = client.get(f"/api/attempts/{aid}/paper", headers=h)
    assert r.status_code == 409 and r.json()["detail"] == "PAUSED"
    r = client.put(f"/api/attempts/{aid}/answers", json={"question_id": 1, "choice": 0}, headers=h)
    assert r.status_code == 409 and r.json()["detail"] == "PAUSED"
    lst = client.get(f"/api/exams/{exam_id()}/attempts", headers=hp).json()
    assert any(x["id"] == aid and x["paused"] and x["pause_count"] == 4 for x in lst)
    # thí sinh không tự tiếp tục được; giám thị thì được
    assert client.post(f"/api/attempts/{aid}/resume", headers=h).status_code == 403
    r = client.post(f"/api/attempts/{aid}/resume", headers=hp)
    assert r.status_code == 200 and r.json()["paused"] is False and r.json()["paused_total_s"] >= 150
    assert client.post(f"/api/attempts/{aid}/resume", headers=hp).status_code == 409   # NOT_PAUSED
    assert client.get(f"/api/attempts/{aid}/paper", headers=h).status_code == 200
    with SessionLocal() as db:
        a = db.get(Attempt, aid)
        a.status, a.started_at, a.paused_total_s, a.pause_count = AttemptStatus.checking, None, 0.0, 0
        a.noise_pause_count = 0
        db.commit()


def test_ws_close_codes_after_accept(client):
    from starlette.websockets import WebSocketDisconnect

    from app.models import AttemptStatus

    with SessionLocal() as db:
        u = db.query(User).filter_by(username="t_cand_done").first()
        if u is None:
            u = User(username="t_cand_done", password_hash=hash_password("pw"), role=Role.candidate)
            db.add(u)
            db.flush()
            db.add(Attempt(exam_id=exam_id(), user_id=u.id, phone_token="tok-done", status=AttemptStatus.submitted))
            db.commit()
        aid = db.query(Attempt).filter_by(user_id=u.id).one().id

    def code_of(url):
        with pytest.raises(WebSocketDisconnect) as e:
            with client.websocket_connect(url) as ws:
                ws.receive_text()
        return e.value.code

    assert code_of(f"/ws/cam/{aid}/top?token=tok-done") == 4400
    assert code_of(f"/ws/cam/{aid}/side?token=sai") == 4401
    assert code_of(f"/ws/cam/{aid}/side?token=tok-done") == 4409
    assert code_of("/ws/cam/999999/side?token=x") == 4401
    assert code_of("/ws/proctor?token=sai") == 4401


def test_seb_file_enables_microphone(client):
    hp = login(client, "t_proctor")
    cfg = plistlib.loads(client.get(f"/api/exams/{exam_id()}/seb", headers=hp).content)
    assert cfg["browserMediaCaptureMicrophone"] is True and cfg["browserMediaCaptureCamera"] is True


# ---------------------------------------------------------------- đăng ký / đèn tín hiệu
def test_register_candidate_only(client):
    body = {"username": "sv_moi", "password": "matkhau1", "full_name": "Sinh Viên Mới"}
    r = client.post("/api/auth/register", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["user"]["role"] == "candidate" and r.json()["token"]
    # trường role (nếu client cố gửi) bị bỏ qua -> vẫn là thí sinh
    assert client.post("/api/auth/register", json={**body, "username": "sv_moi2", "role": "proctor"}).json()["user"]["role"] == "candidate"
    assert client.post("/api/auth/register", json=body).status_code == 409             # trùng tên
    assert client.post("/api/auth/register", json={**body, "username": "AB"}).status_code == 422  # tên không hợp lệ
    assert client.post("/api/auth/register", json={**body, "username": "sv_x", "password": "123"}).status_code == 422
    # đăng ký xong đăng nhập được, nhưng không gọi được API giám thị
    h = {"Authorization": f"Bearer {client.post('/api/auth/login', json={'username': 'sv_moi', 'password': 'matkhau1'}).json()['token']}"}
    assert client.get("/api/exams", headers=h).status_code == 403
    assert client.get("/api/system/info").json()["allow_register"] is True


def test_register_disabled(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "allow_register", False)
    r = client.post("/api/auth/register", json={"username": "sv_tat", "password": "matkhau1", "full_name": "X"})
    assert r.status_code == 403


def test_alert_level_from_open_events(client):
    from app.routers.common import alert_level
    a = Attempt(exam_id=1, user_id=1)
    a.events = []
    assert alert_level(a) == "green"
    a.events = [Event(type="BOOK", severity="medium", status="open", start_ts=0, alert_ts=0)]
    assert alert_level(a) == "yellow"
    a.events.append(Event(type="PHONE", severity="high", status="open", start_ts=0, alert_ts=0))
    assert alert_level(a) == "red"
    a.events[1].status = "dismissed"  # đã duyệt thì không tính
    assert alert_level(a) == "yellow"


def test_audio_profile_noise_only(client):
    h = login(client, "t_cand")
    aid = _cand_attempt(client, h)
    r = client.post(f"/api/attempts/{aid}/audio-profile", json={"noise_db": -55}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["noise_db"] == -55 and r.json()["speech_db"] == -30  # mức giọng mặc định
    with SessionLocal() as db:
        assert db.get(Attempt, aid).audio_profile["raw"]["speech_db"] is None


def test_side_camera_phone_and_usb_replace_each_other(client):
    """Camera phụ: điện thoại (phone_token) hoặc webcam USB (vé WS); kết nối mới thay kết nối cũ (4410)."""
    from starlette.websockets import WebSocketDisconnect

    from app.routers.ws import WS_REPLACED, WS_UNAUTHORIZED
    from app.streaming.service import service

    h = login(client, "t_cand")
    info = client.post(f"/api/me/exams/{exam_id()}/attempt", headers=h).json()
    aid, phone = info["attempt_id"], info["phone_url"].split("t=")[-1]

    def get_info():
        return client.get(f"/api/attempts/{aid}/info", headers=h).json()

    def ticket():
        return client.post(f"/api/candidate/attempts/{aid}/ws-ticket", headers=h).json()["ticket"]

    def wait(cond):
        for _ in range(50):
            if cond():
                return True
            time.sleep(0.02)
        return False

    try:
        with client:  # một event loop chung cho mọi WS (không chờ nạp mô hình)
            with client.websocket_connect(f"/ws/cam/{aid}/side?token={phone}") as w1:
                assert w1.receive_json()["type"] == "hello"
                assert get_info()["side_source"] == "phone" and get_info()["cameras"]["side"]
                t = ticket()
                with client.websocket_connect(f"/ws/cam/{aid}/side?ticket={t}") as w2:
                    assert w2.receive_json()["camera"] == "side"
                    with pytest.raises(WebSocketDisconnect) as e:
                        w1.receive_json()
                    assert e.value.code == WS_REPLACED
                    # kết nối cũ đóng không được làm "mất" camera phụ đang dùng
                    time.sleep(0.1)
                    i = get_info()
                    assert i["side_source"] == "usb" and i["cameras"]["side"] is True
                    with client.websocket_connect(f"/ws/cam/{aid}/side?ticket={t}") as w3:  # vé đã dùng
                        with pytest.raises(WebSocketDisconnect) as e:
                            w3.receive_json()
                        assert e.value.code == WS_UNAUTHORIZED
                    assert get_info()["cameras"]["side"] is True
                assert wait(lambda: not get_info()["cameras"]["side"])
    finally:
        service.end_attempt(aid)

def _in_progress_attempt(username: str) -> int:
    """Lượt thi đang làm (đã xác thực, đã đồng ý) của thí sinh `username` trong ca thi "T"."""
    from datetime import datetime, timezone

    from app.models import AttemptStatus

    with SessionLocal() as db:
        u = User(username=username, password_hash=hash_password("pw"), role=Role.candidate)
        db.add(u)
        db.flush()
        a = Attempt(exam_id=exam_id(), user_id=u.id, phone_token=f"tok-{username}", verified=True,
                    status=AttemptStatus.in_progress, started_at=datetime.now(timezone.utc))
        db.add(a)
        db.commit()
        return a.id


def test_submit_persists_score(client, monkeypatch):
    """Điểm phải được trả về VÀ lưu vào CSDL (từng bị db.refresh ghi đè thành None)."""
    from app.streaming.service import service

    monkeypatch.setattr(service, "loop", None)  # test trước đã đóng event loop -> không phát WS
    hp = login(client, "t_proctor")
    with SessionLocal() as db:  # ghi thẳng CSDL: ca thi dùng chung đã có lượt thi nên API không cho đổi câu hỏi nữa
        e = db.get(Exam, exam_id())
        e.questions = [Question(order=i, text=f"Câu {i}", options=["a", "b"], correct_index=1) for i in range(4)]
        db.commit()
        qids = [q.id for q in e.questions]
    aid = _in_progress_attempt("t_cand_score")
    h = login(client, "t_cand_score")
    for qid, choice in zip(qids, (1, 1, 1, 0), strict=True):  # đúng 3/4
        r = client.put(f"/api/attempts/{aid}/answers", json={"question_id": qid, "choice": choice}, headers=h)
        assert r.status_code == 200, r.text
    r = client.post(f"/api/attempts/{aid}/submit", headers=h).json()
    assert (r["score"], r["correct"], r["total"]) == (7.5, 3, 4)
    assert client.get(f"/api/attempts/{aid}", headers=hp).json()["score"] == 7.5
    rows = client.get(f"/api/exams/{exam_id()}/results", headers=hp).json()["rows"]
    assert next(x for x in rows if x["username"] == "t_cand_score")["score"] == 7.5


def test_monitoring_resumes_after_server_restart(client, monkeypatch):
    """Server khởi động lại giữa giờ thi: thí sinh nối lại camera thì giám sát phải tự chạy tiếp."""
    from app.streaming.service import service

    monkeypatch.setattr(service, "loop", None)
    aid = _in_progress_attempt("t_cand_restart")
    assert service.find_processor(aid) is None  # như vừa khởi động lại: chưa có bộ xử lý
    try:
        with client.websocket_connect(f"/ws/cam/{aid}/side?token=tok-t_cand_restart") as ws:
            assert ws.receive_json()["type"] == "hello"
            assert service.find_processor(aid).active is True
    finally:
        service.end_attempt(aid)


# ---------------------------------------------------------------- quản lý thí sinh (CRUD của giám thị)
def _new_candidate(client, hp, username: str) -> dict:
    r = client.post("/api/candidates", json={"username": username, "password": "matkhau1", "full_name": "Nguyễn A"}, headers=hp)
    assert r.status_code == 200, r.text
    return r.json()


def _login_status(client, username: str, password: str) -> int:
    return client.post("/api/auth/login", json={"username": username, "password": password}).status_code


def _auth(client, username: str, password: str = "matkhau1") -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_candidate_create_validation(client):
    hp = login(client, "t_proctor")
    c = _new_candidate(client, hp, "crud_new")
    try:
        assert c["username"] == "crud_new" and c["role"] == "candidate" and c["has_face"] is False
        assert (c["n_exams"], c["n_attempts"], c["in_progress"]) == (0, 0, False) and c["created_at"]
        ok = {"username": "crud_new2", "password": "matkhau1"}
        assert client.post("/api/candidates", json={**ok, "username": "crud_new"}, headers=hp).status_code == 409
        for bad in ({"username": "ab"}, {"username": "Có Dấu"}, {"password": "123"}, {"full_name": "x" * 129}):
            assert client.post("/api/candidates", json={**ok, **bad}, headers=hp).status_code == 422, bad
    finally:
        assert client.delete(f"/api/candidates/{c['id']}", headers=hp).status_code == 200


def test_candidate_list_counts(client):
    from app.models import AttemptStatus

    hp = login(client, "t_proctor")
    a, b = _new_candidate(client, hp, "crud_cnt_a"), _new_candidate(client, hp, "crud_cnt_b")
    with SessionLocal() as db:
        proctor_id = db.query(User).filter_by(username="t_proctor").one().id
        exams = [Exam(title=f"CRUD {i}", created_by=proctor_id) for i in range(3)]
        for e in exams:
            e.candidates.append(ExamCandidate(user_id=a["id"]))
        db.add_all(exams)
        db.flush()
        db.add_all([
            Attempt(exam_id=exams[0].id, user_id=a["id"], phone_token="c0", status=AttemptStatus.submitted),
            Attempt(exam_id=exams[1].id, user_id=a["id"], phone_token="c1", status=AttemptStatus.in_progress),
        ])
        db.commit()
        exam_ids = [e.id for e in exams]
    try:
        rows = {x["id"]: x for x in client.get("/api/candidates", headers=hp).json()}
        assert all(x["role"] == "candidate" for x in rows.values())
        ra, rb = rows[a["id"]], rows[b["id"]]
        assert (ra["n_exams"], ra["n_attempts"], ra["in_progress"]) == (3, 2, True)
        assert (rb["n_exams"], rb["n_attempts"], rb["in_progress"]) == (0, 0, False)
        # PUT trả cùng số đếm với danh sách
        r = client.put(f"/api/candidates/{a['id']}", json={"full_name": "Nguyễn A"}, headers=hp)
        assert r.json() == ra
    finally:
        with SessionLocal() as db:  # ca đang có người làm bài thì không xoá được
            db.query(Attempt).filter(Attempt.exam_id.in_(exam_ids)).update({"status": AttemptStatus.submitted})
            db.commit()
        for eid in exam_ids:
            assert client.delete(f"/api/exams/{eid}", headers=hp).status_code == 200
        for c in (a, b):
            assert client.delete(f"/api/candidates/{c['id']}", headers=hp).status_code == 200


def test_candidate_update_name_and_password(client):
    hp = login(client, "t_proctor")
    c = _new_candidate(client, hp, "crud_edit")
    url = f"/api/candidates/{c['id']}"
    try:
        r = client.put(url, json={"full_name": "  Trần B ", "username": "doi_ten"}, headers=hp)
        assert r.status_code == 200 and r.json()["full_name"] == "Trần B"
        assert r.json()["username"] == "crud_edit"                       # tên đăng nhập không đổi được
        assert client.put(url, json={"full_name": "Trần B", "password": None}, headers=hp).status_code == 200
        assert _login_status(client, "crud_edit", "matkhau1") == 200     # không gửi/null -> giữ mật khẩu
        for bad in ({"full_name": "   "}, {"full_name": "x" * 129}, {"full_name": "B", "password": "123"}, {}):
            assert client.put(url, json=bad, headers=hp).status_code == 422, bad
        assert client.put(url, json={"full_name": "Trần B", "password": "matkhau2"}, headers=hp).status_code == 200
        assert _login_status(client, "crud_edit", "matkhau1") == 401
        assert _login_status(client, "crud_edit", "matkhau2") == 200
    finally:
        assert client.delete(url, headers=hp).status_code == 200


def test_candidate_api_permissions(client):
    hp, hc = login(client, "t_proctor"), login(client, "t_cand")
    with SessionLocal() as db:
        pid = db.query(User).filter_by(username="t_proctor").one().id
        cid = db.query(User).filter_by(username="t_cand").one().id
    # tài khoản giám thị và id không tồn tại: đều coi như không có thí sinh này
    for uid in (pid, 999999):
        for r in (client.put(f"/api/candidates/{uid}", json={"full_name": "X", "password": "matkhau9"}, headers=hp),
                  client.delete(f"/api/candidates/{uid}", headers=hp)):
            assert r.status_code == 404 and r.json()["detail"] == "Không tìm thấy thí sinh"
    login(client, "t_proctor")  # mật khẩu giám thị không đổi
    for h, code in ((hc, 403), ({}, 401)):
        assert client.get("/api/candidates", headers=h).status_code == code
        assert client.post("/api/candidates", json={"username": "crud_x", "password": "matkhau1"}, headers=h).status_code == code
        assert client.put(f"/api/candidates/{cid}", json={"full_name": "X"}, headers=h).status_code == code
        assert client.delete(f"/api/candidates/{cid}", headers=h).status_code == code


def test_candidate_delete_blocked_then_cleans_everything(client, monkeypatch):
    from app.models import Answer, AttemptStatus, Question
    from app.streaming.service import service

    monkeypatch.setattr(service, "loop", None)
    s = get_settings()
    hp = login(client, "t_proctor")
    c = _new_candidate(client, hp, "crud_del")
    uid, url = c["id"], f"/api/candidates/{c['id']}"
    with SessionLocal() as db:
        e = Exam(title="CRUD xoá", created_by=db.query(User).filter_by(username="t_proctor").one().id)
        e.questions.append(Question(text="Câu", options=["a", "b"], correct_index=0))
        e.candidates.append(ExamCandidate(user_id=uid))
        db.add(e)
        db.commit()
        eid, qid = e.id, e.questions[0].id
    aid = client.post(f"/api/me/exams/{eid}/attempt", headers=_auth(client, "crud_del")).json()["attempt_id"]
    # file của thí sinh, và thư mục của lượt thi khác có tên gần giống (không được xoá nhầm)
    mine = [s.faces_dir / f"user_{uid}.jpg", s.faces_dir / f"user_{uid}_self.jpg",
            s.evidence_dir / f"attempt_{aid}" / "clip1" / "0000.jpg",
            s.recordings_dir / f"attempt_{aid}_20260101_080000" / "main" / "0000001.jpg",
            s.recordings_dir / f"attempt_{aid}_20260101_090000" / "main.csv"]
    others = [s.faces_dir / f"user_{uid}0.jpg", s.evidence_dir / f"attempt_{aid}0" / "a.jpg",
              s.recordings_dir / f"attempt_{aid}0_20260101_080000" / "main.csv"]
    for p in mine + others:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    try:
        with SessionLocal() as db:
            a = db.get(Attempt, aid)
            a.status = AttemptStatus.in_progress
            a.answers.append(Answer(question_id=qid, choice=0))
            a.events.append(Event(type="PHONE", start_ts=1.0, alert_ts=1.0))
            db.commit()
        r = client.delete(url, headers=hp)
        assert r.status_code == 409 and "dừng bài thi" in r.json()["detail"]
        assert service.find_processor(aid) is not None and all(p.exists() for p in mine)  # chưa đụng gì

        with SessionLocal() as db:
            db.get(Attempt, aid).status = AttemptStatus.checking
            db.commit()
        r = client.delete(url, headers=hp)
        assert r.status_code == 200 and r.json() == {"ok": True}
        assert service.find_processor(aid) is None
        with SessionLocal() as db:
            assert db.get(User, uid) is None
            assert db.query(ExamCandidate).filter_by(user_id=uid).count() == 0
            assert db.query(Attempt).filter_by(user_id=uid).count() == 0
            assert db.query(Answer).filter_by(attempt_id=aid).count() == 0
            assert db.query(Event).filter_by(attempt_id=aid).count() == 0
            assert db.get(Exam, eid) is not None  # ca thi vẫn còn
        assert not any(p.exists() for p in mine) and not (s.evidence_dir / f"attempt_{aid}").exists()
        assert not list(s.recordings_dir.glob(f"attempt_{aid}_*"))
        assert all(p.exists() for p in others)
        assert client.delete(url, headers=hp).status_code == 404
    finally:
        service.end_attempt(aid)
        client.delete(f"/api/exams/{eid}", headers=hp)
        for p in others:
            p.unlink(missing_ok=True)
            if p.parent != s.faces_dir:
                p.parent.rmdir()


def test_old_token_rejected_after_id_reuse(client):
    """SQLite cấp lại id vừa xoá: token của người cũ không được đăng nhập thành người mới."""
    hp = login(client, "t_proctor")
    old = _new_candidate(client, hp, "crud_old")
    h_old = _auth(client, "crud_old")
    assert client.get("/api/auth/me", headers=h_old).json()["username"] == "crud_old"
    assert client.delete(f"/api/candidates/{old['id']}", headers=hp).status_code == 200
    assert client.get("/api/auth/me", headers=h_old).status_code == 401
    new = _new_candidate(client, hp, "crud_reuse")
    try:
        assert new["id"] == old["id"]  # đúng tình huống cần chặn
        assert client.get("/api/auth/me", headers=h_old).status_code == 401
        assert client.get("/api/auth/me", headers=_auth(client, "crud_reuse")).json()["username"] == "crud_reuse"
    finally:
        assert client.delete(f"/api/candidates/{new['id']}", headers=hp).status_code == 200


def test_token_without_username_rejected_everywhere(client):
    """Token kiểu cũ (chỉ có sub + role) bị từ chối ở REST, API file và WS giám thị."""
    import jwt
    from starlette.websockets import WebSocketDisconnect

    s = get_settings()
    with SessionLocal() as db:
        pid = db.query(User).filter_by(username="t_proctor").one().id
    legacy = jwt.encode({"sub": str(pid), "role": "proctor", "exp": int(time.time()) + 600}, s.secret_key, algorithm="HS256")
    assert client.get("/api/candidates", headers={"Authorization": f"Bearer {legacy}"}).status_code == 401
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect(f"/ws/proctor?token={legacy}") as ws:
            ws.receive_text()
    assert e.value.code == 4401
    good = login(client, "t_proctor")["Authorization"].split()[1]
    cand = login(client, "t_cand")["Authorization"].split()[1]
    f1, f2 = s.faces_dir / "t_token.jpg", s.evidence_dir / "t_token.jpg"
    try:
        for f, url in ((f1, "/api/files/faces/t_token.jpg"), (f2, "/api/files/evidence/t_token.jpg")):
            f.write_bytes(b"x")
            assert [client.get(url, params={"token": t}).status_code for t in (legacy, cand, good)] == [401, 403, 200]
    finally:
        f1.unlink(missing_ok=True)
        f2.unlink(missing_ok=True)


# ---------------------------------------------------------------- giám thị dừng (đình chỉ) bài thi
REASON = "Dùng điện thoại nhiều lần"


def _terminate(client, h, aid, reason=REASON):
    return client.post(f"/api/attempts/{aid}/terminate", json={"reason": reason}, headers=h)


def _exam_with_attempt(client, hp, username: str, n_correct: int = 0, status: str = "in_progress", **fields) -> tuple[int, int, int]:
    """Ca thi riêng 4 câu + thí sinh có lượt thi, đã lưu `n_correct` đáp án đúng. Trả về (exam, user, attempt)."""
    from datetime import datetime, timezone

    from app.models import Answer, AttemptStatus, Question

    uid = _new_candidate(client, hp, username)["id"]
    with SessionLocal() as db:
        e = Exam(title=f"Đình chỉ {username}", require_side_camera=False,
                 created_by=db.query(User).filter_by(username="t_proctor").one().id)
        e.questions.extend(Question(order=i, text=f"Câu {i}", options=["a", "b"], correct_index=1) for i in range(4))
        e.candidates.append(ExamCandidate(user_id=uid))
        db.add(e)
        db.flush()
        a = Attempt(exam_id=e.id, user_id=uid, phone_token=f"tok-{username}", verified=True, status=AttemptStatus(status),
                    started_at=datetime.now(timezone.utc) if status == "in_progress" else None, **fields)
        a.answers.extend(Answer(question_id=q.id, choice=1) for q in e.questions[:n_correct])
        db.add(a)
        db.commit()
        return e.id, uid, a.id


def _cleanup(client, hp, eid: int, uid: int, aid: int) -> None:
    from app.streaming.service import service

    service.end_attempt(aid)
    client.delete(f"/api/exams/{eid}", headers=hp)
    client.delete(f"/api/candidates/{uid}", headers=hp)


def _assert_candidate_blocked(client, h, eid: int, aid: int) -> None:
    """Mọi API làm bài trả TERMINATED; info / danh sách ca thi / submit cho biết lý do nhưng không lộ điểm."""
    for r in (client.get(f"/api/attempts/{aid}/paper", headers=h),
              client.put(f"/api/attempts/{aid}/answers", json={"question_id": 1, "choice": 0}, headers=h),
              client.post(f"/api/attempts/{aid}/start", headers=h),
              client.post(f"/api/me/exams/{eid}/attempt", headers=h),
              client.post(f"/api/candidate/attempts/{aid}/ws-ticket", headers=h),
              client.post(f"/api/attempts/{aid}/audio-profile", json={"noise_db": -50}, headers=h)):
        assert r.status_code == 409 and r.json() == {"detail": "TERMINATED"}, r.request.url
    info = client.get(f"/api/attempts/{aid}/info", headers=h)
    assert info.status_code == 200 and "score" not in info.json()
    assert (info.json()["status"], info.json()["terminated"], info.json()["terminate_reason"]) == ("submitted", True, REASON)
    assert client.post(f"/api/attempts/{aid}/submit", headers=h).json() == {
        "submitted": True, "terminated": True, "terminate_reason": REASON, "score": None}
    row = next(x for x in client.get("/api/me/exams", headers=h).json() if x["exam_id"] == eid)
    assert (row["status"], row["terminated"], row["terminate_reason"], row["score"]) == ("submitted", True, REASON, None)


def test_terminate_in_progress_notifies_then_closes_cameras(client):
    from starlette.websockets import WebSocketDisconnect

    from app.streaming.frames import Frame
    from app.streaming.service import service

    hp = login(client, "t_proctor")
    eid, uid, aid = _exam_with_attempt(client, hp, "stop_run", n_correct=3)
    h = _auth(client, "stop_run")
    with SessionLocal() as db:
        stale = db.get(Attempt, aid)      # như một request đã nạp lượt thi trước khi giám thị dừng
        _ = stale.user, stale.exam
    try:
        with client:  # một event loop chung cho request và WS
            ptok, ctok = (x["Authorization"].split()[1] for x in (hp, h))
            with client.websocket_connect(f"/ws/proctor?token={ptok}") as wp, \
                    client.websocket_connect(f"/ws/cam/{aid}/main?token={ctok}") as wm, \
                    client.websocket_connect(f"/ws/cam/{aid}/side?token=tok-stop_run") as ws:
                assert wm.receive_json()["type"] == "hello" and ws.receive_json()["type"] == "hello"
                proc = service.find_processor(aid)
                assert proc.active is True
                assert _terminate(client, h, aid).status_code == 403        # thí sinh không tự gọi được
                assert _terminate(client, hp, aid, "x" * 501).status_code == 422
                r = _terminate(client, hp, aid, f"  {REASON} ")
                assert r.status_code == 200, r.text
                out = r.json()
                assert (out["status"], out["score"], out["terminated"], out["terminate_reason"]) == ("submitted", 7.5, True, REASON)
                assert out["terminated_at"] and out["submitted_at"]
                # camera chính: nhận lý do TRƯỚC rồi mới bị đóng; camera phụ bị đóng luôn
                m = wm.receive_json()
                while m["type"] != "terminated":
                    m = wm.receive_json()
                assert m == {"type": "terminated", "reason": REASON}
                for conn in (wm, ws):
                    with pytest.raises(WebSocketDisconnect) as e:
                        conn.receive_json()
                    assert e.value.code == 4409
                m = wp.receive_json()
                while m["type"] != "attempt":
                    m = wp.receive_json()
                assert m == {"type": "attempt", "attempt_id": aid, "exam_id": eid, "status": "submitted", "score": 7.5,
                             "terminated": True}
                # khung hình / sự kiện tới muộn: không ghi cảnh báo, không tạo lại bộ xử lý
                proc.push_frame(Frame("side", 1, time.time(), time.time(), b"x", 4, 3))
                proc.engine.instant("TAB_SWITCH", time.time())
                proc.set_connected("main", False)
                assert service.get_processor(stale) is None and service.find_processor(aid) is None
                assert aid not in service.candidates and aid not in service.side_conns
                with client.websocket_connect(f"/ws/cam/{aid}/side?token=tok-stop_run") as late:
                    with pytest.raises(WebSocketDisconnect) as e:
                        late.receive_json()
                    assert e.value.code == 4409
            time.sleep(0.3)
            with SessionLocal() as db:
                assert db.query(Event).filter_by(attempt_id=aid).count() == 0   # kể cả CAMERA_LOST
                a = db.get(Attempt, aid)
                assert a.terminated_by == db.query(User).filter_by(username="t_proctor").one().id
            _assert_candidate_blocked(client, h, eid, aid)
            assert _terminate(client, hp, aid, "lần hai").status_code == 409
            assert _terminate(client, hp, 999999).status_code == 404
            d = client.get(f"/api/attempts/{aid}", headers=hp).json()
            assert (d["score"], d["terminated"], d["terminate_reason"]) == (7.5, True, REASON)
            rows = client.get(f"/api/exams/{eid}/results", headers=hp).json()["rows"]
            assert [(x["terminated"], x["terminate_reason"], x["score"]) for x in rows] == [(True, REASON, 7.5)]
    finally:
        service.loop = None  # event loop của lifespan đã đóng
        _cleanup(client, hp, eid, uid, aid)


@pytest.mark.parametrize("status", ["pending", "checking"])
def test_terminate_before_start(client, monkeypatch, status):
    from app.streaming.service import service

    monkeypatch.setattr(service, "loop", None)
    hp = login(client, "t_proctor")
    eid, uid, aid = _exam_with_attempt(client, hp, f"stop_{status}", status=status)
    h = _auth(client, f"stop_{status}")
    try:
        for action in ("pause", "resume"):  # chưa làm bài thì không có gì để tạm dừng
            assert client.post(f"/api/attempts/{aid}/{action}", headers=hp).json()["detail"] == "NOT_IN_PROGRESS"
        assert client.post(f"/api/me/exams/{eid}/attempt", headers=h).status_code == 200  # đang mở phòng chờ
        assert service.find_processor(aid) is not None
        r = _terminate(client, hp, aid)
        assert r.status_code == 200 and r.json()["terminated"] is True and r.json()["score"] == 0.0
        assert service.find_processor(aid) is None
        _assert_candidate_blocked(client, h, eid, aid)
        assert service.find_processor(aid) is None
    finally:
        _cleanup(client, hp, eid, uid, aid)


def test_terminate_abandoned_attempt_then_delete_candidate(client, monkeypatch):
    """Lượt thi bỏ dở kẹt in_progress, không còn kết nối/bộ xử lý: dừng được rồi xoá được thí sinh."""
    from app.streaming.service import service

    monkeypatch.setattr(service, "loop", None)
    hp = login(client, "t_proctor")
    eid, uid, aid = _exam_with_attempt(client, hp, "stop_left", n_correct=2)
    try:
        assert service.find_processor(aid) is None
        r = client.delete(f"/api/candidates/{uid}", headers=hp)
        assert r.status_code == 409 and "dừng bài thi" in r.json()["detail"]
        r = _terminate(client, hp, aid)
        assert r.status_code == 200 and r.json()["score"] == 5.0
        assert _terminate(client, hp, aid).json()["detail"] == "ALREADY_ENDED"
        assert client.delete(f"/api/candidates/{uid}", headers=hp).status_code == 200
        with SessionLocal() as db:
            assert db.get(Attempt, aid) is None
    finally:
        _cleanup(client, hp, eid, uid, aid)


def test_terminate_while_paused(client, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from app.streaming.service import service

    monkeypatch.setattr(service, "loop", None)
    hp = login(client, "t_proctor")
    eid, uid, aid = _exam_with_attempt(client, hp, "stop_paused", n_correct=1, pause_count=4, paused_total_s=60.0,
                                       paused_at=datetime.now(timezone.utc) - timedelta(seconds=30))
    try:
        with SessionLocal() as db:
            proc = service.get_processor(db.get(Attempt, aid))
        assert proc.pause.paused
        r = _terminate(client, hp, aid)
        assert r.status_code == 200 and r.json()["score"] == 2.5
        assert r.json()["paused"] is False and abs(r.json()["paused_total_s"] - 90) < 3   # chốt thời gian dừng
        assert proc.proctor_resume() is False                                              # không mở lại được
        assert client.post(f"/api/attempts/{aid}/resume", headers=hp).json()["detail"] == "NOT_IN_PROGRESS"
        _assert_candidate_blocked(client, _auth(client, "stop_paused"), eid, aid)         # TERMINATED, không phải PAUSED
    finally:
        _cleanup(client, hp, eid, uid, aid)


def test_terminate_after_normal_submit_rejected(client, monkeypatch):
    """Đã nộp bình thường: không đình chỉ được nữa, API thí sinh giữ mã lỗi cũ."""
    from app.streaming.service import service

    monkeypatch.setattr(service, "loop", None)
    hp = login(client, "t_proctor")
    eid, uid, aid = _exam_with_attempt(client, hp, "stop_done", n_correct=4)
    h = _auth(client, "stop_done")
    try:
        assert client.post(f"/api/attempts/{aid}/submit", headers=h).json()["score"] == 10.0
        r = _terminate(client, hp, aid)
        assert r.status_code == 409 and r.json()["detail"] == "ALREADY_ENDED"
        assert client.post(f"/api/attempts/{aid}/submit", headers=h).json() == {"submitted": True, "score": 10.0}
        assert client.get(f"/api/attempts/{aid}/paper", headers=h).status_code == 400
        assert client.post(f"/api/me/exams/{eid}/attempt", headers=h).json()["detail"] == "Bạn đã nộp bài"
        row = client.get("/api/me/exams", headers=h).json()[0]
        assert row["score"] == 10.0 and row["terminated"] is False and row["terminate_reason"] is None
    finally:
        _cleanup(client, hp, eid, uid, aid)


@pytest.mark.parametrize("body", [None, {}, {"reason": None}, {"reason": "  "}])
def test_terminate_reason_is_optional(client, monkeypatch, body):
    from app.streaming.service import service

    monkeypatch.setattr(service, "loop", None)
    hp = login(client, "t_proctor")
    eid, uid, aid = _exam_with_attempt(client, hp, "stop_noreason")
    try:
        r = client.post(f"/api/attempts/{aid}/terminate", headers=hp, **({} if body is None else {"json": body}))
        assert r.status_code == 200, r.text
        assert r.json()["terminated"] is True and r.json()["terminate_reason"] is None
        info = client.get(f"/api/attempts/{aid}/info", headers=_auth(client, "stop_noreason")).json()
        assert info["terminated"] is True and info["terminate_reason"] is None
    finally:
        _cleanup(client, hp, eid, uid, aid)


def test_half_open_camera_is_still_closed(monkeypatch):
    """Kết nối nửa mở (gửi bị treo) vẫn bị đóng bằng đúng mã sau thời gian chờ."""
    import asyncio

    from app.streaming import service as service_mod

    monkeypatch.setattr(service_mod, "CLOSE_SEND_TIMEOUT_S", 0.05)
    closed = []

    class StuckWS:
        async def send_text(self, _):
            await asyncio.sleep(3600)

        async def close(self, code):
            closed.append(code)

    asyncio.run(asyncio.wait_for(service_mod.ProctorService._send_and_close(StuckWS(), "{}", 4409), 5))
    assert closed == [4409]


def test_desk_line_removed(client):
    hp, h = login(client, "t_proctor"), login(client, "t_cand")
    info = client.post(f"/api/me/exams/{exam_id()}/attempt", headers=h).json()
    aid, tok = info["attempt_id"], info["phone_url"].split("t=")[-1]
    try:
        assert client.get(f"/api/phone/{aid}/info", params={"t": tok}).json() == {"attempt_id": aid, "status": info["status"]}
        # frontend đã build có route GET bắt mọi đường dẫn nên PUT lạ trả 405 thay vì 404
        assert client.put(f"/api/attempts/{aid}/desk-line", json={"desk_line": 0.5}, headers=h).status_code in (404, 405)
        assert client.put(f"/api/phone/{aid}/desk-line", params={"t": tok}, json={"desk_line": 0.5}).status_code in (404, 405)
        for d in (info, client.get(f"/api/attempts/{aid}", headers=hp).json(), client.get(f"/api/attempts/{aid}/live", headers=hp).json()):
            assert "desk_line" not in d
    finally:
        from app.streaming.service import service
        service.end_attempt(aid)


# ---------------------------------------------------------------- tạm dừng / tiếp tục (giám thị, mất thiết bị)
def _db_pause(aid: int) -> tuple:
    with SessionLocal() as db:
        a = db.get(Attempt, aid)
        return a.paused_at is not None, a.pause_reason, a.pause_count, a.noise_pause_count


@pytest.mark.parametrize("with_processor", [False, True])
def test_proctor_pause_and_resume(client, monkeypatch, with_processor):
    """Có hay không có bộ xử lý đang chạy đều cho cùng kết quả."""
    from app.streaming.service import service

    monkeypatch.setattr(service, "loop", None)
    monkeypatch.setattr(service.s, "device_lost_pause_s", 600.0)
    monkeypatch.setattr(service.s, "network_lost_pause_s", 600.0)  # không để mất camera chen vào
    name = f"hold_{'proc' if with_processor else 'db'}"
    hp = login(client, "t_proctor")
    eid, uid, aid = _exam_with_attempt(client, hp, name)
    h = _auth(client, name)

    def act(action, headers=hp):
        return client.post(f"/api/attempts/{aid}/{action}", headers=headers)
    try:
        if with_processor:
            with SessionLocal() as db:
                assert service.get_processor(db.get(Attempt, aid)).active
        assert act("pause", h).status_code == 403 and act("pause", {}).status_code == 401
        assert client.post("/api/attempts/999999/pause", headers=hp).status_code == 404
        assert act("resume").json()["detail"] == "NOT_PAUSED"
        r = act("pause")
        assert r.status_code == 200 and r.json() == {"ok": True, "paused": True, "pause_reason": "PROCTOR", "pause_count": 1,
                                                     "paused_total_s": 0.0}
        r = act("pause")
        assert r.status_code == 409 and r.json()["detail"] == "ALREADY_PAUSED"
        assert (service.find_processor(aid) is not None) is with_processor
        info = client.get(f"/api/attempts/{aid}/info", headers=h).json()
        assert (info["paused"], info["pause_reason"], info["pause_reasons"], info["pause_manual"]) == (True, "PROCTOR", ["PROCTOR"], True)
        assert info["devices"] == {"main": False, "side": None, "mic": False}
        row = client.get(f"/api/attempts/{aid}", headers=hp).json()
        assert (row["paused"], row["pause_reason"], row["pause_manual"]) == (True, "PROCTOR", True)
        assert client.get(f"/api/attempts/{aid}/paper", headers=h).json()["detail"] == "PAUSED"
        r = act("resume")
        assert r.status_code == 200 and (r.json()["paused"], r.json()["pause_reason"], r.json()["pause_count"]) == (False, None, 1)
        assert client.get(f"/api/attempts/{aid}/paper", headers=h).status_code == 200
        # đang dừng vì ồn (tự tiếp tục được) -> giám thị chuyển thành dừng thủ công, không tính lần mới
        if with_processor:
            p = service.find_processor(aid)
            with p._audio_lock:
                assert p.pause.add("LOUD_NOISE", time.time())
                p._publish_pause()
            assert _db_pause(aid) == (True, "LOUD_NOISE", 2, 1)
            assert act("pause").json()["pause_reason"] == "PROCTOR"
            assert _db_pause(aid) == (True, "PROCTOR", 2, 1)
        # nộp bài khi đang dừng: chốt thời gian dừng, xoá lý do
        elif act("pause").status_code != 200:
            raise AssertionError
        assert client.post(f"/api/attempts/{aid}/submit", headers=h).status_code == 200
        assert _db_pause(aid)[:3] == (False, None, 2)
        assert act("pause").json()["detail"] == "NOT_IN_PROGRESS"
    finally:
        _cleanup(client, hp, eid, uid, aid)


def test_pause_reason_survives_restart(client, monkeypatch):
    """Server khởi động lại: giữ lý do + chế độ thủ công; lượt đang thi không nối lại camera thì vẫn bị dừng."""
    from app.streaming.service import service

    monkeypatch.setattr(service, "loop", None)
    monkeypatch.setattr(service.s, "device_lost_pause_s", 600.0)
    monkeypatch.setattr(service.s, "network_lost_pause_s", 600.0)
    hp = login(client, "t_proctor")
    held = _exam_with_attempt(client, hp, "boot_held")
    running = _exam_with_attempt(client, hp, "boot_run")
    expired = _exam_with_attempt(client, hp, "boot_expired")
    try:
        from datetime import datetime, timedelta, timezone
        with SessionLocal() as db:
            db.get(Attempt, expired[2]).started_at = datetime.now(timezone.utc) - timedelta(days=1)
            db.commit()
        assert client.post(f"/api/attempts/{held[2]}/pause", headers=hp).status_code == 200
        service.shutdown()
        assert not service.processors
        service.restore_active()
        p = service.find_processor(held[2])
        assert p.active and p.pause.manual and p.pause.reasons == ("PROCTOR",) and p.pause.count == 1
        assert service.find_processor(expired[2]) is None          # hết giờ từ lâu: không cần giám sát nữa
        p = service.find_processor(running[2])
        assert p.active and not p.pause.paused
        p.check_devices(time.time() + 599)                          # còn trong thời gian ân hạn
        assert not p.pause.paused
        p.check_devices(time.time() + 601)
        assert _db_pause(running[2]) == (True, "CAMERA_MAIN_LOST", 1, 0)
    finally:
        service.shutdown()
        for x in (held, running, expired):
            _cleanup(client, hp, *x)


def test_ws_pause_messages_and_side_reconnect_while_paused(client, monkeypatch):
    from app.streaming.service import service

    monkeypatch.setattr(service.s, "device_lost_pause_s", 600.0)
    monkeypatch.setattr(service.s, "network_lost_pause_s", 600.0)
    hp = login(client, "t_proctor")
    eid, uid, aid = _exam_with_attempt(client, hp, "hold_ws")
    h = _auth(client, "hold_ws")

    def next_of(conn, *types):
        m = conn.receive_json()
        while m["type"] not in types:
            m = conn.receive_json()
        return m
    try:
        with client:
            url = f"/ws/cam/{aid}/main?token={h['Authorization'].split()[1]}"
            with client.websocket_connect(url) as wm:
                assert wm.receive_json()["type"] == "hello"
                assert client.post(f"/api/attempts/{aid}/pause", headers=hp).status_code == 200
                m = next_of(wm, "pause")
                assert (m["reason"], m["reasons"], m["pause_count"], m["manual_resume"]) == ("PROCTOR", ["PROCTOR"], 1, True)
                assert "Giám thị" in m["message"] and "Đồng hồ" in m["message"] and set(m) == {
                    "type", "reason", "reasons", "pause_count", "manual_resume", "message"}
            with client.websocket_connect(url) as wm:  # nối lại khi đang dừng -> báo ngay sau hello
                assert wm.receive_json()["type"] == "hello" and wm.receive_json()["type"] == "pause"
                with client.websocket_connect(f"/ws/cam/{aid}/side?token=tok-hold_ws") as ws:
                    assert ws.receive_json()["type"] == "hello"
                    assert client.get(f"/api/attempts/{aid}/info", headers=h).json()["paused"] is True
                assert client.post(f"/api/attempts/{aid}/resume", headers=hp).status_code == 200
                assert next_of(wm, "resume") == {"type": "resume", "pause_count": 1, "by": "proctor"}
    finally:
        service.loop = None
        _cleanup(client, hp, eid, uid, aid)


def test_submit_closes_side_camera(client):
    """Thí sinh tự nộp bài: camera phụ (điện thoại) phải được báo kết thúc, không quay và gửi hình tiếp."""
    from starlette.websockets import WebSocketDisconnect

    from app.streaming.service import service

    hp = login(client, "t_proctor")
    eid, uid, aid = _exam_with_attempt(client, hp, "submit_side", n_correct=4)
    h = _auth(client, "submit_side")
    try:
        with client:
            with client.websocket_connect(f"/ws/cam/{aid}/side?token=tok-submit_side") as ws:
                assert ws.receive_json()["type"] == "hello"
                r = client.post(f"/api/attempts/{aid}/submit", headers=h).json()
                assert r["score"] == 10.0 and "terminated" not in r
                with pytest.raises(WebSocketDisconnect) as e:
                    while True:
                        ws.receive_json()
                assert e.value.code == 4409
    finally:
        service.loop = None
        _cleanup(client, hp, eid, uid, aid)


def test_main_camera_reconnect_replaces_half_open_connection(client):
    """Rớt mạng: thí sinh nối lại trước khi server biết kết nối cũ đã chết. Kết nối cũ đóng sau không được làm mất webcam."""
    from starlette.websockets import WebSocketDisconnect

    from app.streaming.frames import build_packet
    from app.streaming.service import service

    hp = login(client, "t_proctor")
    eid, uid, aid = _exam_with_attempt(client, hp, "half_open")
    url = f"/ws/cam/{aid}/main?token={_auth(client, 'half_open')['Authorization'].split()[1]}"
    try:
        with client, client.websocket_connect(url) as old:
            assert old.receive_json()["ack"] is True
            old.send_bytes(build_packet(7, time.time(), b"x"))
            assert old.receive_json() == {"type": "ack", "seq": 7}
            with client.websocket_connect(url) as new:
                assert new.receive_json()["type"] == "hello"
                with pytest.raises(WebSocketDisconnect) as e:
                    old.receive_json()
                assert e.value.code == 4410
                time.sleep(0.1)
                p = service.find_processor(aid)
                assert p.connected["main"] is True and len(service.candidates[aid]) == 1
                new.send_text('{"type":"camera_ended"}')
                new.send_bytes(b"bad")
                new.send_text('{"type":"ping","t0":1}')
                assert new.receive_json()["type"] == "pong"
                assert "main" in p.devices._fault
    finally:
        service.loop = None
        _cleanup(client, hp, eid, uid, aid)


def test_proctor_gets_status_only_for_subscribed_attempts(client):
    from app.streaming.service import service

    hp = login(client, "t_proctor")
    tok = hp["Authorization"].split()[1]
    full = {"type": "status", "attempt_id": 1, "exam_id": 9, "net": {}, "features": {"x": 1}}
    try:
        with client, client.websocket_connect(f"/ws/proctor?token={tok}") as grid, \
                client.websocket_connect(f"/ws/proctor?token={tok}") as detail:
            grid.send_json({"type": "subscribe", "attempts": [1, 2], "full_rate": [], "ack": True})
            detail.send_json({"type": "subscribe", "attempts": [1], "full_rate": [1]})
            for c in (grid, detail):
                c.send_json({"type": "ping"})
                assert c.receive_json()["type"] == "pong"
            for m in (full, {**full, "attempt_id": 2}, {"type": "alert", "attempt_id": 3}):
                service.emit(m["attempt_id"], 9, dict(m))
            got = [grid.receive_json() for _ in range(3)]
            assert [(m["type"], m["attempt_id"]) for m in got] == [("status", 1), ("status", 2), ("alert", 3)]
            assert "features" not in got[0] and "net" in got[0]      # lưới chỉ nhận phần cần hiển thị
            assert detail.receive_json() == full and detail.receive_json()["type"] == "alert"
            grid.send_json({"type": "subscribe", "attempts": [1], "full_rate": []})   # giao diện cũ: không báo nhận
            grid.send_json({"type": "ping"})
            assert grid.receive_json()["type"] == "pong"
            service.emit(1, 9, dict(full))
            assert grid.receive_json() == full
    finally:
        service.loop = None


def test_exam_events_newest_first_without_dismissed(client):
    from app.db import SessionLocal
    from app.models import Attempt, Event

    aid = _in_progress_attempt("t_evlist")
    with SessionLocal() as db:
        eid = db.get(Attempt, aid).exam_id
        evs = [Event(attempt_id=aid, type="PHONE", severity="high", start_ts=t, alert_ts=t,
                     status="dismissed" if t == 3.0 else "open") for t in (9e9, 9e9 + 2, 3.0, 9e9 + 1)]
        db.add_all(evs)
        db.commit()
        ids = [e.id for e in evs]
    hp = login(client, "t_proctor")
    try:
        got = client.get(f"/api/exams/{eid}/events?limit=3", headers=hp).json()
        assert [e["id"] for e in got] == [ids[1], ids[3], ids[0]] and got[0]["attempt_id"] == aid
        assert ids[2] not in [e["id"] for e in client.get(f"/api/exams/{eid}/events?limit=500", headers=hp).json()]
        assert client.get(f"/api/exams/{eid}/events", headers=login(client, "t_cand")).status_code == 403
        assert client.get("/api/exams/999999/events", headers=hp).status_code == 404
    finally:
        with SessionLocal() as db:
            db.query(Event).filter(Event.id.in_(ids)).delete()
            db.commit()


# ---------------------------------------------------------------- sửa / xoá ca thi khi đã có lượt thi
@pytest.fixture
def exam_with_attempt(client, monkeypatch):
    """Ca thi riêng có 2 câu hỏi và một thí sinh đã mở lượt thi: (id ca thi, id lượt thi, header giám thị, header thí sinh)."""
    from app.streaming.service import service

    monkeypatch.setattr(service, "loop", None)
    hp = login(client, "t_proctor")
    uid = _new_candidate(client, hp, "exam_edit")["id"]
    eid = client.post("/api/exams", json={"title": "Sửa ca", "require_side_camera": False}, headers=hp).json()["id"]
    assert client.put(f"/api/exams/{eid}/questions", json=QS, headers=hp).status_code == 200
    client.put(f"/api/exams/{eid}/candidates", json=[uid], headers=hp)
    h = _auth(client, "exam_edit")
    aid = client.post(f"/api/me/exams/{eid}/attempt", headers=h).json()["attempt_id"]
    yield eid, aid, hp, h
    _set_status(aid, AttemptStatus.checking)
    client.delete(f"/api/exams/{eid}", headers=hp)
    assert client.delete(f"/api/candidates/{uid}", headers=hp).status_code == 200


QS = [{"text": f"Câu {i}", "options": ["a", "b"], "correct_index": 0} for i in range(2)]


def _set_status(aid, status):
    with SessionLocal() as db:
        a = db.get(Attempt, aid)
        if a:
            a.status, a.started_at = status, utcnow()
            db.commit()


def test_questions_locked_once_someone_started(client, exam_with_attempt):
    """Lưu lại câu hỏi giữa giờ thi từng xoá sạch đáp án của mọi thí sinh."""
    eid, aid, hp, h = exam_with_attempt
    url = f"/api/exams/{eid}/questions"
    changed = [{**QS[0], "text": "Câu đã sửa"}, QS[1]]
    assert client.put(url, json=changed, headers=hp).status_code == 200    # chưa ai bắt đầu: vẫn sửa được
    qid = client.put(url, json=QS, headers=hp).json()[0]["id"]
    for status in (AttemptStatus.in_progress, AttemptStatus.submitted):
        _set_status(aid, AttemptStatus.in_progress)
        assert client.put(f"/api/attempts/{aid}/answers", json={"question_id": qid, "choice": 1}, headers=h).status_code == 200
        _set_status(aid, status)
        r = client.put(url, json=changed, headers=hp)
        assert r.status_code == 409 and "đã có thí sinh làm bài" in r.json()["detail"]
        assert client.post(f"{url}/import", files={"file": ("q.json", json.dumps(QS))}, headers=hp).status_code == 409
        r = client.put(url, json=QS, headers=hp)                            # bấm lưu mà không đổi gì
        assert r.status_code == 200 and r.json()[0]["id"] == qid
        with SessionLocal() as db:
            assert [(x.question_id, x.choice) for x in db.query(Answer).filter_by(attempt_id=aid)] == [(qid, 1)]


def test_delete_exam_blocked_while_in_progress(client, exam_with_attempt):
    eid, aid, hp, _ = exam_with_attempt
    _set_status(aid, AttemptStatus.in_progress)
    assert client.delete(f"/api/exams/{eid}", headers=hp).status_code == 409
    with SessionLocal() as db:
        assert db.get(Attempt, aid) is not None


def test_deleted_exam_leaves_nothing_for_reused_attempt_id(client, exam_with_attempt):
    """SQLite cấp lại id lượt thi: lượt mới từng dùng tiếp bộ xử lý (khuôn mặt tham chiếu) của thí sinh cũ."""
    from app.streaming.service import service

    eid, aid, hp, h = exam_with_attempt
    s = get_settings()
    old = service.find_processor(aid)
    old.ref_embedding = "khuôn mặt cũ"
    ev = s.evidence_dir / f"attempt_{aid}" / "a.jpg"
    ev.write_bytes(b"x")
    assert client.delete(f"/api/exams/{eid}", headers=hp).status_code == 200
    assert service.find_processor(aid) is None and old._stop.is_set()
    assert not ev.parent.exists()

    uid = client.get("/api/auth/me", headers=h).json()["id"]
    eid2 = client.post("/api/exams", json={"title": "Ca mới"}, headers=hp).json()["id"]
    client.put(f"/api/exams/{eid2}/candidates", json=[uid], headers=hp)
    new = client.post(f"/api/me/exams/{eid2}/attempt", headers=h).json()["attempt_id"]
    try:
        assert new == aid                                                    # đúng tình huống id bị dùng lại
        assert service.find_processor(new) is not old and service.find_processor(new).ref_embedding is None
    finally:
        client.delete(f"/api/exams/{eid2}", headers=hp)


# ---------------------------------------------------------------- xác thực khuôn mặt không chặn event loop
def test_face_endpoints_never_block_event_loop(client, exam_with_attempt, monkeypatch):
    from app.routers import candidate, common, proctor
    from app.streaming.service import service

    # Endpoint `async def` mà gọi mô hình thì đứng cả server; `def` được FastAPI chạy ở luồng riêng
    assert not any(asyncio.iscoroutinefunction(f) for f in (candidate.verify_face, proctor.upload_photo, common.read_image))
    _, aid, _, h = exam_with_attempt
    monkeypatch.setattr(service, "analyzer", None)
    monkeypatch.setattr(service, "analyzer_error", None)
    service.analyzer_ready.clear()
    t0 = time.perf_counter()
    r = client.post(f"/api/attempts/{aid}/verify-face", files={"file": ("a.jpg", b"x")}, headers=h)
    assert r.status_code == 503 and r.headers["Retry-After"] and "khởi động" in r.json()["detail"]
    assert time.perf_counter() - t0 < 5                                      # trước đây chờ tới 60 s
