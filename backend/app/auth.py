"""Xác thực: băm mật khẩu PBKDF2 và JWT."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import Role, User

_ITER = 200_000
_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITER)
    return f"pbkdf2${_ITER}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, it, salt_b64, dk_b64 = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(it))
        return hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except ValueError:
        return False


def create_token(user: User) -> str:
    s = get_settings()
    payload = {
        "sub": str(user.id),
        "username": user.username,
        "role": user.role.value,
        "exp": int(time.time()) + s.token_ttl_hours * 3600,
    }
    return jwt.encode(payload, s.secret_key, algorithm="HS256")


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, get_settings().secret_key, algorithms=["HS256"])
    except jwt.PyJWTError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token không hợp lệ") from e


def user_from_token(db: Session, token: str) -> User:
    """Người dùng của token. SQLite cấp lại id của tài khoản đã xoá cho tài khoản mới, nên id khớp là chưa đủ:
    username trong token phải khớp (token cũ không có username cũng bị từ chối, chỉ cần đăng nhập lại)."""
    data = decode_token(token)
    user = db.get(User, int(data["sub"]))
    if not user or data.get("username") != user.username:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Người dùng không tồn tại")
    return user


def current_user(
    cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if cred is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Chưa đăng nhập")
    return user_from_token(db, cred.credentials)


def require_proctor(user: User = Depends(current_user)) -> User:
    if user.role != Role.proctor:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ dành cho giám thị")
    return user


def require_candidate(user: User = Depends(current_user)) -> User:
    if user.role != Role.candidate:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ dành cho thí sinh")
    return user
