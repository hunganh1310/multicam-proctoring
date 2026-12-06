import hashlib
import plistlib

import pytest
from starlette.requests import Request

from app import seb
from app.config import get_settings


def make_request(path="/api/attempts/1/info", query="", headers=None, scheme="http", server=("testserver", 80)):
    hs = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    scope = {"type": "http", "method": "GET", "path": path, "raw_path": path.encode(), "query_string": query.encode(),
             "headers": hs, "scheme": scheme, "server": server, "client": ("1.2.3.4", 5555), "root_path": ""}
    return Request(scope)


def test_seb_json_sorts_case_insensitive_and_drops_meta():
    cfg = {"originatorVersion": "SEB_Win_3.5", "allowWLAN": True, "allowAudio": False, "Zeta": 1,
           "allowWlan": False, "empty": {}, "nested": {"b": 1, "A": [{"y": 2, "X": "s"}]}, "arr": []}
    js = seb.seb_json(cfg)
    assert js == ('{"allowAudio":false,"allowWLAN":true,"allowWlan":false,"arr":[],'
                  '"nested":{"A":[{"X":"s","y":2}],"b":1},"Zeta":1}')
    assert "originatorVersion" not in js and " " not in js


def test_seb_json_no_escaping_and_types():
    cfg = {"rule": "^.*?:\\/\\/example\\.com", "url": "ws:\\localhost:8706", "data": b"\x01\x02", "r": 0.1}
    js = seb.seb_json(cfg)
    assert '"rule":"^.*?:\\/\\/example\\.com"' in js      # dấu \ giữ nguyên, không escape
    assert '"url":"ws:\\localhost:8706"' in js
    assert '"data":"AQI="' in js and '"r":0.1' in js


def test_config_key_is_sha256_of_seb_json():
    cfg = seb.build_seb_config("https://exam.vercel.app", "https://13-250-1-2.sslip.io", "thoat")
    key = seb.config_key(cfg)
    assert key == hashlib.sha256(seb.seb_json(cfg).encode()).hexdigest() and len(key) == 64
    assert cfg["startURL"] == "https://exam.vercel.app/candidate"
    assert cfg["sendBrowserExamKey"] is True
    assert [r["expression"] for r in cfg["URLFilterRules"]] == ["exam.vercel.app", "13-250-1-2.sslip.io"]
    assert cfg["hashedQuitPassword"] == hashlib.sha256(b"thoat").hexdigest()
    # file .seb là XML plist đọc lại được, Config Key tính từ file trùng với từ dict
    raw = seb.seb_file_bytes(cfg)
    assert raw.startswith(b"<?xml")
    assert seb.config_key(plistlib.loads(raw)) == key
    # đổi mật khẩu thoát -> Config Key đổi
    assert seb.config_key(seb.build_seb_config("https://exam.vercel.app", "https://13-250-1-2.sslip.io")) != key


def test_config_key_hash_strips_fragment():
    k = "a" * 64
    assert seb.config_key_hash("https://x.io/p?q=1#frag", k) == hashlib.sha256(("https://x.io/p?q=1" + k).encode()).hexdigest()


def test_public_url_uses_forwarded_headers():
    r = make_request("/api/attempts/3/info", "a=1", {"host": "127.0.0.1:8000", "x-forwarded-proto": "https",
                                                       "x-forwarded-host": "13-250-1-2.sslip.io"})
    assert seb.request_public_urls(r)[0] == "https://13-250-1-2.sslip.io/api/attempts/3/info?a=1"


def test_verify_header_and_js_fallback(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "public_base_url", "https://exam.vercel.app")
    key = "b" * 64
    url = "https://api.example.io/api/attempts/3/info"
    good = seb.config_key_hash(url, key)
    hdr = {"host": "api.example.io", "x-forwarded-proto": "https"}
    assert seb.verify_seb_request(make_request("/api/attempts/3/info", headers={**hdr, seb.HEADER_CONFIG_KEY_HASH: good}), key)
    assert not seb.verify_seb_request(make_request("/api/attempts/3/info", headers={**hdr, seb.HEADER_CONFIG_KEY_HASH: "0" * 64}), key)
    assert not seb.verify_seb_request(make_request("/api/attempts/3/info", headers=hdr), key)
    # sai URL (đường dẫn khác) -> hash khác
    assert not seb.verify_seb_request(make_request("/api/attempts/4/info", headers={**hdr, seb.HEADER_CONFIG_KEY_HASH: good}), key)
    # dự phòng JS: configKey đã băm với URL trang frontend
    page = "https://exam.vercel.app/candidate/exam/3#top"
    js = seb.config_key_hash(page, key)
    assert seb.verify_seb_request(make_request(headers={seb.HEADER_JS_CONFIG_KEY: js, seb.HEADER_PAGE_URL: page}), key)
    # trang không thuộc frontend chính thức -> từ chối
    evil = "https://evil.io/x"
    assert not seb.verify_seb_request(
        make_request(headers={seb.HEADER_JS_CONFIG_KEY: seb.config_key_hash(evil, key), seb.HEADER_PAGE_URL: evil}), key)


def test_ws_ticket_single_use_and_expiry():
    store = seb.TicketStore()
    t = store.issue(5, 7, ttl_s=60)
    assert store.consume(t, 6) is None          # sai lượt thi (vé cũng bị huỷ)
    t = store.issue(5, 7, ttl_s=60)
    assert store.consume(t, 5) == 7
    assert store.consume(t, 5) is None          # dùng một lần
    t = store.issue(5, 7, ttl_s=-1)
    assert store.consume(t, 5) is None          # hết hạn


@pytest.mark.parametrize("key", ["", None])
def test_require_seb_noop_when_not_enforced(key):
    class E:
        seb_config_key = key
        seb_quit_password = None
    seb.require_seb(make_request(), None, E())  # không ném lỗi khi SEB_ENFORCE=false
