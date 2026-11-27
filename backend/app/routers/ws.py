"""WebSocket: nhận khung hình từ camera thí sinh và đẩy sự kiện cho giám thị."""
from __future__ import annotations

import json
import logging
import time

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from ..auth import user_from_token
from ..db import SessionLocal
from ..models import Attempt, AttemptStatus, Role
from ..streaming.frames import parse_packet
from ..streaming.service import ProctorClient, service
from ..streaming.sync import CAMERAS

log = logging.getLogger(__name__)
router = APIRouter()


def _authorize_camera(attempt_id: int, camera: str, token: str) -> Attempt | None:
    with SessionLocal() as db:
        a = db.get(Attempt, attempt_id)
        if not a or a.status == AttemptStatus.submitted:
            return None
        if camera == "side":
            ok = token == a.phone_token
        else:
            try:
                u = user_from_token(db, token)
            except HTTPException:
                return None
            ok = u.id == a.user_id
        if not ok:
            return None
        _ = a.user, a.exam  # nạp quan hệ trước khi đóng session
        return a


async def _handle_text(ws: WebSocket, text: str) -> None:
    """Giao thức đồng bộ đồng hồ kiểu NTP: client gửi t0, server trả về thời điểm server."""
    try:
        msg = json.loads(text)
    except ValueError:
        return
    if msg.get("type") == "ping":
        await ws.send_text(json.dumps({"type": "pong", "t0": msg.get("t0"), "ts": time.time() * 1000.0}))


@router.websocket("/ws/cam/{attempt_id}/{camera}")
async def camera_ws(ws: WebSocket, attempt_id: int, camera: str, token: str = ""):
    if camera not in CAMERAS:
        await ws.close(code=4400)
        return
    attempt = _authorize_camera(attempt_id, camera, token)
    if attempt is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    proc = service.get_processor(attempt)
    proc.set_connected(camera, True)
    if camera == "main":
        service.candidates.setdefault(attempt_id, set()).add(ws)
    await ws.send_text(json.dumps({"type": "hello", "camera": camera, "server_ts": time.time() * 1000.0}))
    n = 0
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                try:
                    frame = parse_packet(camera, msg["bytes"])
                except ValueError:
                    continue
                proc.push_frame(frame)
                n += 1
                if n % 50 == 0:  # báo lại cho client độ trễ một chiều ước lượng
                    await ws.send_text(json.dumps({"type": "stats", "received": n,
                                                   "one_way_ms": round((frame.recv_ts - frame.ts) * 1000, 1)}))
            elif msg.get("text") is not None:
                await _handle_text(ws, msg["text"])
    except WebSocketDisconnect:
        pass
    finally:
        if camera == "main":
            service.candidates.get(attempt_id, set()).discard(ws)
        if service.find_processor(attempt_id) is proc:
            proc.set_connected(camera, False)


@router.websocket("/ws/proctor")
async def proctor_ws(ws: WebSocket, token: str = ""):
    with SessionLocal() as db:
        try:
            u = user_from_token(db, token)
        except HTTPException:
            u = None
    if u is None or u.role != Role.proctor:
        await ws.close(code=4401)
        return
    await ws.accept()
    client = ProctorClient(ws, u.id)
    service.proctors.add(client)
    try:
        while True:
            text = await ws.receive_text()
            try:
                msg = json.loads(text)
            except ValueError:
                continue
            t = msg.get("type")
            if t == "subscribe":
                client.subscriptions = set(int(x) for x in msg.get("attempts", []))
                client.full_rate = set(int(x) for x in msg.get("full_rate", []))
            elif t == "ping":
                await ws.send_text(json.dumps({"type": "pong", "t0": msg.get("t0"), "ts": time.time() * 1000.0}))
    except WebSocketDisconnect:
        pass
    finally:
        service.proctors.discard(client)
