"""WebSocket: nhận khung hình từ camera thí sinh và đẩy sự kiện cho giám thị."""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from collections.abc import Awaitable, Callable

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from ..auth import user_from_token
from ..config import get_settings
from ..db import SessionLocal
from ..models import Attempt, AttemptStatus, Role
from ..audio.buffer import CHANNELS, SAMPLE_RATE, is_audio_packet, parse_audio_packet
from ..seb import tickets
from ..streaming.frames import parse_packet
from ..streaming.service import ProctorClient, service
from ..streaming.sync import CAMERAS

log = logging.getLogger(__name__)
router = APIRouter()

# Mã đóng WebSocket (gửi SAU khi accept để trình duyệt nhận được mã, thay vì chỉ thấy 1006)
WS_BAD_CAMERA = 4400
WS_UNAUTHORIZED = 4401
WS_SUBMITTED = 4409     # đã nộp bài hoặc bị giám thị đình chỉ
WS_REPLACED = 4410      # đã có kết nối mới hơn của cùng camera (điện thoại <-> webcam USB, hoặc nối lại sau khi rớt mạng)
# Mã đóng khi phía thí sinh chủ động đóng (dừng camera, rời trang). Rớt mạng: 1005 (uvicorn báo mã này khi TCP đứt mà
# không có gói đóng) hoặc 1006; trình duyệt tự bỏ kết nối đang kẹt để nối lại: 4000.
CLEAN_CLOSE = (1000, 1001)

_closing: set[asyncio.Task] = set()  # giữ tham chiếu để task đóng kết nối không bị thu gom


def _close_replaced(ws: WebSocket) -> None:
    """Đóng kết nối camera cũ ở nền: kết nối nửa mở có thể khiến bắt tay đóng chờ tới hàng chục giây."""
    async def run() -> None:
        try:
            await ws.close(code=WS_REPLACED)
        except Exception:  # noqa: BLE001 - kết nối cũ đã chết
            pass
    t = asyncio.create_task(run())
    _closing.add(t)
    t.add_done_callback(_closing.discard)


def _authorize_camera(attempt_id: int, camera: str, token: str, ticket: str = "") -> Attempt | None:
    """Camera phụ: `phone_token` (điện thoại) hoặc vé WS (webcam USB mở ngay trong trang thi). Camera chính: vé WS dùng một lần (`ticket`, đã qua kiểm tra SEB);
    khi SEB_ENFORCE=false vẫn chấp nhận JWT thí sinh qua `token` (luồng dev cũ)."""
    return _authorize_camera_code(attempt_id, camera, token, ticket)[0]


def _authorize_camera_code(attempt_id: int, camera: str, token: str, ticket: str = "") -> tuple[Attempt | None, int]:
    """Như `_authorize_camera` nhưng trả thêm mã đóng: 0 (hợp lệ), 4401 (sai xác thực), 4409 (đã nộp bài).
    Xác thực trước rồi mới báo "đã nộp" để không lộ trạng thái lượt thi cho người không có quyền."""
    with SessionLocal() as db:
        a = db.get(Attempt, attempt_id)
        if not a:
            return None, WS_UNAUTHORIZED
        if camera == "side" and not ticket:
            ok = bool(token) and secrets.compare_digest(token, a.phone_token)
        elif ticket:
            ok = tickets.consume(ticket, attempt_id) == a.user_id
        elif token and not get_settings().seb_enforce:
            try:
                u = user_from_token(db, token)
            except HTTPException:
                return None, WS_UNAUTHORIZED
            ok = u.id == a.user_id
        else:
            ok = False
        if not ok:
            return None, WS_UNAUTHORIZED
        if a.status == AttemptStatus.submitted:
            return None, WS_SUBMITTED
        _ = a.user, a.exam  # nạp quan hệ trước khi đóng session
        return a, 0


async def _handle_text(reply: Callable[[dict], Awaitable[None]], text: str, proc=None, camera: str = "") -> None:
    """Thông điệp text từ camera: `ping` (đồng bộ đồng hồ kiểu NTP) và `stats_client` (thống kê phía client)."""
    try:
        msg = json.loads(text)
    except ValueError:
        return
    if not isinstance(msg, dict):
        return
    t = msg.get("type")
    if t == "ping":
        await reply({"type": "pong", "t0": msg.get("t0"), "ts": time.time() * 1000.0})
    elif t == "stats_client" and proc is not None:
        proc.set_client_stats(camera, msg)
    elif t == "camera_ended" and proc is not None:  # camera bị rút trong khi mạng vẫn tốt
        proc.devices.fault(camera, time.time())


@router.websocket("/ws/cam/{attempt_id}/{camera}")
async def camera_ws(ws: WebSocket, attempt_id: int, camera: str, token: str = "", ticket: str = ""):
    # accept() trước rồi mới đóng với mã riêng: đóng trước khi accept thì trình duyệt chỉ thấy 1006
    await ws.accept()
    if camera not in CAMERAS:
        await ws.close(code=WS_BAD_CAMERA)
        return
    attempt, code = _authorize_camera_code(attempt_id, camera, token, ticket)
    if attempt is None:
        await ws.close(code=code)
        return
    proc = service.get_processor(attempt)
    if proc is None:  # vừa kết thúc giữa lúc xác thực và lúc này
        await ws.close(code=WS_SUBMITTED)
        return
    # Mỗi camera mỗi lúc chỉ một kết nối: kết nối mới thay kết nối cũ để hai nguồn không trộn vào một bộ đệm, và để
    # kết nối cũ đã chết vì rớt mạng (server chưa biết) không báo mất camera sau khi thí sinh đã nối lại
    conns = service.side_conns if camera == "side" else service.main_conns
    old = conns.get(attempt_id)
    conns[attempt_id] = ws
    if old is not None:
        service.candidates.get(attempt_id, set()).discard(old)
        _close_replaced(old)
    if camera == "side":
        # Vé WS chỉ cấp cho trang thi -> webcam USB; điện thoại dùng phone_token
        proc.side_source = "usb" if ticket else "phone"
    proc.set_connected(camera, True)
    if camera == "main":
        service.candidates.setdefault(attempt_id, set()).add(ws)
    # capture_hz: client chụp tại các mốc k·P theo đồng hồ server, P = 1000/capture_hz ms (lưới chung 2 camera)
    hello = {"type": "hello", "camera": camera, "server_ts": time.time() * 1000.0,
             "capture_hz": get_settings().effective_capture_hz,
             "ack": True}  # server báo nhận từng khung: client biết khung nào còn kẹt trên đường truyền
    if camera == "main":  # âm thanh gửi chung WS camera chính (gói AUD1)
        hello["audio"] = {"codec": "mulaw", "rate": SAMPLE_RATE, "channels": CHANNELS,
                          "chunk_ms": round(1000.0 / get_settings().effective_capture_hz)}
    n, clean, gone = 0, False, False

    async def reply(m: dict) -> None:
        """Trả lời thí sinh. Client đã đóng thì thôi gửi, nhưng vẫn đọc nốt các gói đã nhận và mã đóng thật."""
        nonlocal gone
        if gone:
            return
        try:
            await ws.send_text(json.dumps(m))
        except WebSocketDisconnect:
            gone = True
        except RuntimeError:  # server vừa đóng kết nối này (bài thi bị đình chỉ): vòng nhận sẽ tự dừng
            pass

    try:
        await ws.send_text(json.dumps(hello))
        if (camera == "main" and proc.pause.paused  # kết nối lại khi đang tạm dừng -> báo ngay
                and ws.application_state == WebSocketState.CONNECTED):
            await ws.send_text(json.dumps(proc.pause.message()))
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                clean = msg.get("code") in CLEAN_CLOSE
                break
            if not gone and ws.application_state != WebSocketState.CONNECTED:
                break  # server đã đóng (bài thi bị đình chỉ), bỏ các gói tới muộn
            if conns.get(attempt_id) is not ws:
                break  # đã bị thay bằng nguồn khác
            if msg.get("bytes") is not None:
                data = msg["bytes"]
                if is_audio_packet(data):
                    if camera != "main":
                        continue
                    try:
                        proc.push_audio(parse_audio_packet(data))
                    except ValueError:
                        continue
                    continue
                try:
                    frame = parse_packet(camera, data)
                except ValueError:
                    continue
                proc.push_frame(frame)
                await reply({"type": "ack", "seq": frame.seq})
                n += 1
                if n % 50 == 0:  # báo lại cho client độ trễ một chiều ước lượng
                    await reply({"type": "stats", "received": n, "one_way_ms": round((frame.recv_ts - frame.ts) * 1000, 1)})
            elif msg.get("text") is not None:
                await _handle_text(reply, msg["text"], proc, camera)
    except WebSocketDisconnect:
        pass
    finally:
        if camera == "main":
            service.candidates.get(attempt_id, set()).discard(ws)
        replaced = conns.get(attempt_id) is not ws
        if not replaced:
            conns.pop(attempt_id, None)
        if not replaced and service.find_processor(attempt_id) is proc:
            proc.set_connected(camera, False, clean)


@router.websocket("/ws/proctor")
async def proctor_ws(ws: WebSocket, token: str = ""):
    with SessionLocal() as db:
        try:
            u = user_from_token(db, token)
        except HTTPException:
            u = None
    await ws.accept()
    if u is None or u.role != Role.proctor:
        await ws.close(code=WS_UNAUTHORIZED)
        return
    client = ProctorClient(ws, u.id)
    service.proctors.add(client)
    sender = asyncio.create_task(client.run())
    try:
        while True:
            text = await ws.receive_text()
            try:
                msg = json.loads(text)
            except ValueError:
                continue
            t = msg.get("type")
            if t == "subscribe":
                client.subscribe({int(x) for x in msg.get("attempts", [])}, {int(x) for x in msg.get("full_rate", [])},
                                 bool(msg.get("ack")))
            elif t == "ack":
                client.on_ack(int(msg.get("n") or 0))
            elif t == "ping":
                client.send_text(json.dumps({"type": "pong", "t0": msg.get("t0"), "ts": time.time() * 1000.0}))
    except WebSocketDisconnect:
        pass
    finally:
        service.proctors.discard(client)
        sender.cancel()
