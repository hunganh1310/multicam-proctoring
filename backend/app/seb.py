"""Safe Exam Browser (SEB): sinh file cấu hình `.seb`, tính Config Key và kiểm tra header.

Tham chiếu: https://safeexambrowser.org/developer/seb-config-key.html

Config Key = Base16(SHA-256(SEB-JSON)), trong đó SEB-JSON là dict cấu hình (plist) sau khi:
  * bỏ khoá `originatorVersion`;
  * sắp xếp khoá của mọi `<dict>` (kể cả lồng nhau, trong mảng) theo thứ tự chữ cái
    không phân biệt hoa thường, không phụ thuộc ngôn ngữ;
  * bỏ các cặp khoá/giá trị có giá trị là `<dict>` rỗng;
  * không thêm khoảng trắng, không escape ký tự (kể cả `\\` và `/`);
  * `<data>` -> Base64, `<date>` -> ISO 8601, `<real>` -> số làm tròn đúng (0.1 thay vì 0.10000000000000001).

Mỗi yêu cầu HTTP từ SEB kèm `X-SafeExamBrowser-ConfigKeyHash = Base16(SHA-256(url_không_fragment + config_key))`.
Biến JS `SafeExamBrowser.security.configKey` cũng là giá trị đã băm với URL trang hiện tại.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import plistlib
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

from .config import Settings, get_settings

SEB_REQUIRED = "SEB_REQUIRED"
HEADER_CONFIG_KEY_HASH = "X-SafeExamBrowser-ConfigKeyHash"
HEADER_JS_CONFIG_KEY = "X-SEB-ConfigKey-JS"
HEADER_PAGE_URL = "X-SEB-Page-URL"


# ---------------------------------------------------------------- Config Key
def _json_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        # repr: biểu diễn ngắn nhất làm tròn đúng (0.1); số nguyên dạng real ghi không có phần thập phân
        return str(int(v)) if v.is_integer() else repr(v)
    if isinstance(v, str):
        return '"' + v + '"'          # SEB-JSON không escape ký tự
    if isinstance(v, (bytes, bytearray)):
        return '"' + base64.b64encode(bytes(v)).decode("ascii") + '"'
    if isinstance(v, datetime):
        d = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        return '"' + d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") + '"'
    if isinstance(v, dict):
        return _json_dict(v)
    if isinstance(v, (list, tuple)):
        return "[" + ",".join(_json_value(x) for x in v) + "]"
    raise TypeError(f"Kiểu không hỗ trợ trong cấu hình SEB: {type(v).__name__}")


def _json_dict(d: dict) -> str:
    items = []
    for k in sorted(d, key=lambda s: (s.lower(), s)):
        v = d[k]
        if isinstance(v, dict) and not v:
            continue  # bỏ <dict> rỗng
        items.append('"' + k + '":' + _json_value(v))
    return "{" + ",".join(items) + "}"


def seb_json(config: dict) -> str:
    """Chuỗi SEB-JSON chuẩn hoá dùng để tính Config Key."""
    return _json_dict({k: v for k, v in config.items() if k != "originatorVersion"})


def config_key(config: dict) -> str:
    return hashlib.sha256(seb_json(config).encode("utf-8")).hexdigest()


def config_key_hash(url: str, key: str) -> str:
    """Giá trị header `X-SafeExamBrowser-ConfigKeyHash` cho URL `url`."""
    return hashlib.sha256((url.split("#", 1)[0] + key.lower()).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- file .seb
def _origin(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


def _filter_expression(url: str) -> str:
    """Biểu thức bộ lọc URL dạng SEB (không regex): host[:port] -> cho phép toàn bộ site đó."""
    return urlsplit(url).netloc


def build_seb_config(frontend_base: str, api_base: str | None, quit_password: str | None = None) -> dict:
    """Dict cấu hình SEB cho một ca thi.

    Chỉ dùng khoá đã đối chiếu với mã nguồn/tài liệu SEB (Windows `Keys.cs`, ghi chú phát hành macOS).
    """
    frontend_base = frontend_base.rstrip("/")
    hosts = [frontend_base] + ([api_base.rstrip("/")] if api_base else [])
    rules, seen = [], set()
    for h in hosts:
        expr = _filter_expression(h)
        if expr and expr not in seen:
            seen.add(expr)
            rules.append({"action": 1, "active": True, "expression": expr, "regex": False})
    cfg: dict[str, Any] = {
        "sebConfigPurpose": 0,                    # 0 = khởi động bài thi
        "startURL": f"{frontend_base}/candidate",
        "sendBrowserExamKey": True,               # gửi header X-SafeExamBrowser-*
        "allowQuit": True,
        "browserWindowAllowReload": True,
        "showReloadButton": True,
        "browserMediaCaptureCamera": True,        # SEB macOS/iOS >= 3.1.1: cho phép webcam (WebRTC)
        "browserMediaCaptureMicrophone": True,     # bắt buộc thu âm (giám sát âm thanh)
        "URLFilterEnable": True,
        "URLFilterEnableContentFilter": False,    # chỉ lọc điều hướng, không chặn XHR/WS tới API
        "URLFilterRules": rules,
    }
    if quit_password:
        cfg["hashedQuitPassword"] = hashlib.sha256(quit_password.encode("utf-8")).hexdigest()
    return cfg


def seb_file_bytes(config: dict) -> bytes:
    """File `.seb` không mã hoá: XML plist thuần (SEB nhận dạng tiền tố `<?xml`)."""
    return plistlib.dumps(config, fmt=plistlib.FMT_XML, sort_keys=True)


def exam_seb_config(exam, s: Settings | None = None) -> dict:
    from .utils import public_base_url  # noqa: PLC0415  (tránh vòng import)

    s = s or get_settings()
    return build_seb_config(public_base_url(), s.api_public_url, exam.seb_quit_password)


def ensure_exam_key(db, exam) -> str:
    """Config Key của ca thi; nếu chưa có thì tính từ cấu hình sinh ra và lưu lại."""
    if not exam.seb_config_key:
        exam.seb_config_key = config_key(exam_seb_config(exam))
        db.commit()
    return exam.seb_config_key


# ---------------------------------------------------------------- kiểm tra yêu cầu
def request_public_urls(request: Request, s: Settings | None = None) -> list[str]:
    """Các URL công khai có thể mà SEB đã dùng để gửi yêu cầu này (không fragment).

    1) Dựng từ X-Forwarded-Proto / X-Forwarded-Host (reverse proxy) hoặc Host;
    2) PROCTOR_API_PUBLIC_URL + đường dẫn (khi proxy không chuyển tiếp Host).
    """
    s = s or get_settings()
    path = request.scope.get("raw_path", b"").decode("latin-1") or request.url.path
    qs = request.scope.get("query_string", b"").decode("latin-1")
    tail = path + (f"?{qs}" if qs else "")
    h = request.headers
    proto = (h.get("x-forwarded-proto") or request.url.scheme).split(",")[0].strip()
    host = (h.get("x-forwarded-host") or h.get("host") or request.url.netloc).split(",")[0].strip()
    out = [f"{proto}://{host}{tail}"]
    if s.api_public_url:
        alt = s.api_public_url.rstrip("/") + tail
        if alt not in out:
            out.append(alt)
    return out


def _eq(a: str, b: str) -> bool:
    return hmac.compare_digest(a.strip().lower().encode(), b.strip().lower().encode())


def verify_seb_request(request: Request, key: str, s: Settings | None = None) -> bool:
    s = s or get_settings()
    key = key.lower()
    sent = request.headers.get(HEADER_CONFIG_KEY_HASH)
    if sent:
        if any(_eq(config_key_hash(u, key), sent) for u in request_public_urls(request, s)):
            return True
    js, page = request.headers.get(HEADER_JS_CONFIG_KEY), request.headers.get(HEADER_PAGE_URL)
    if js and page:
        page = page.split("#", 1)[0]
        if s.public_base_url and _origin(page) != _origin(s.public_base_url):
            return False  # trang phải thuộc frontend chính thức
        return _eq(config_key_hash(page, key), js)
    return False


def require_seb(request: Request, db, exam) -> None:
    """Gọi trong endpoint thí sinh; ném 403 SEB_REQUIRED nếu đang bắt buộc SEB mà header sai/thiếu."""
    s = get_settings()
    if not s.seb_enforce:
        return
    if not verify_seb_request(request, ensure_exam_key(db, exam), s):
        raise HTTPException(403, SEB_REQUIRED)


# ---------------------------------------------------------------- vé WebSocket
@dataclass
class _Ticket:
    attempt_id: int
    user_id: int
    expires: float


class TicketStore:
    """Vé ngắn hạn, dùng một lần, cho WS camera chính (lưu trong bộ nhớ tiến trình)."""

    def __init__(self) -> None:
        self._items: dict[str, _Ticket] = {}
        self._lock = threading.Lock()

    def issue(self, attempt_id: int, user_id: int, ttl_s: float) -> str:
        t = secrets.token_urlsafe(24)
        now = time.time()
        with self._lock:
            self._items = {k: v for k, v in self._items.items() if v.expires > now}
            self._items[t] = _Ticket(attempt_id, user_id, now + ttl_s)
        return t

    def consume(self, ticket: str, attempt_id: int) -> int | None:
        """Trả user_id nếu vé hợp lệ cho lượt thi này (và huỷ vé), ngược lại None."""
        if not ticket:
            return None
        with self._lock:
            item = self._items.pop(ticket, None)
        if item is None or item.expires < time.time() or item.attempt_id != attempt_id:
            return None
        return item.user_id


tickets = TicketStore()
