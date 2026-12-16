from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..auth import create_token, current_user, hash_password, verify_password
from ..config import get_settings
from ..db import get_db
from ..models import Role, User
from ..ratelimit import LoginLimiter
from ..schemas import LoginIn, RegisterIn, TokenOut, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])
_s = get_settings()
limiter = LoginLimiter(_s.login_max_failures, _s.login_window_s)
# Đếm số tài khoản tạo mới theo IP (cả lớp chung một mạng vẫn đăng ký được)
register_limiter = LoginLimiter(_s.register_max_per_ip, _s.register_window_s)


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


@router.post("/register", response_model=TokenOut)
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    """Thí sinh tự đăng ký rồi được đăng nhập luôn. Chỉ tạo được vai trò thí sinh; giám thị do quản trị
    tạo. Thí sinh chỉ thấy ca thi sau khi giám thị thêm vào danh sách của ca thi."""
    if not get_settings().allow_register:
        raise HTTPException(403, "Hệ thống không cho phép tự đăng ký")
    # Chống tạo tài khoản hàng loạt từ một IP
    ip = request.client.host if request.client else "?"
    wait = register_limiter.retry_after(ip, "")
    if wait > 0:
        raise HTTPException(429, f"Đăng ký quá nhiều tài khoản, thử lại sau {int(wait)} giây",
                            headers={"Retry-After": str(int(wait))})
    if db.query(User).filter(User.username == body.username).first():
        raise HTTPException(409, "Tên đăng nhập đã được sử dụng")
    register_limiter.fail(ip, "")  # mỗi tài khoản tạo thành công tính 1 lượt
    u = User(username=body.username, password_hash=hash_password(body.password),
             full_name=body.full_name.strip(), role=Role.candidate)
    db.add(u)
    db.commit()
    return TokenOut(token=create_token(u), user=user_out(u))


@router.get("/me", response_model=UserOut)
def me(u: User = Depends(current_user)):
    return user_out(u)
