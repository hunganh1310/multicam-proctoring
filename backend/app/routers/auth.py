from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..auth import create_token, current_user, verify_password
from ..config import get_settings
from ..db import get_db
from ..models import User
from ..ratelimit import LoginLimiter
from ..schemas import LoginIn, TokenOut, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])
_s = get_settings()
limiter = LoginLimiter(_s.login_max_failures, _s.login_window_s)


def user_out(u: User) -> UserOut:
    return UserOut(id=u.id, username=u.username, full_name=u.full_name, role=u.role.value, has_face=u.face_embedding is not None)


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "?"
    wait = limiter.retry_after(ip, body.username)
    if wait > 0:
        raise HTTPException(429, f"Đăng nhập sai quá nhiều lần, thử lại sau {int(wait)} giây",
                            headers={"Retry-After": str(int(wait))})
    u = db.query(User).filter(User.username == body.username).first()
    if not u or not verify_password(body.password, u.password_hash):
        limiter.fail(ip, body.username)
        raise HTTPException(401, "Sai tên đăng nhập hoặc mật khẩu")
    limiter.reset(ip, body.username)
    return TokenOut(token=create_token(u), user=user_out(u))


@router.get("/me", response_model=UserOut)
def me(u: User = Depends(current_user)):
    return user_out(u)
