"""Test API (không chạy lifespan -> không nạp mô hình CV). DB nằm trong thư mục tạm (conftest)."""
import os
import plistlib
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app import seb
from app.auth import hash_password
from app.config import Settings, get_settings
from app.db import SessionLocal, init_db, migrate
from app.main import app
from app.models import Attempt, Event, Exam, ExamCandidate, Role, User
from app.ratelimit import LoginLimiter
from app.retention import purge_old_evidence


@pytest.fixture(scope="module")
def client():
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
                          "attempts.audio_profile"}  # bảng events không có trong DB cũ -> bỏ qua
    assert "consent_at" in {c["name"] for c in inspect(eng).get_columns("attempts")}
    assert migrate(eng) == []  # chạy lại không lỗi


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

    h = login(client, "t_cand")
    hp = login(client, "t_proctor")
    aid = _cand_attempt(client, h)
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        a = db.get(Attempt, aid)
        a.status = AttemptStatus.in_progress
        a.started_at = now - timedelta(minutes=10)
        a.paused_total_s = 120.0
        a.paused_at = now - timedelta(seconds=30)
        a.pause_count = 4
        db.commit()
        dur = db.get(Exam, a.exam_id).duration_min * 60
    info = client.get(f"/api/attempts/{aid}/info", headers=h).json()
    assert info["paused"] is True and info["pause_count"] == 4 and info["pause_manual"] is True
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
    qs = [{"text": f"Câu {i}", "options": ["a", "b"], "correct_index": 1} for i in range(4)]
    qids = [q["id"] for q in client.put(f"/api/exams/{exam_id()}/questions", json=qs, headers=hp).json()]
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
