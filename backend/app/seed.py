"""Tạo dữ liệu mặc định: tài khoản giám thị + (tùy chọn) ca thi demo."""
from __future__ import annotations

import sys

from .auth import hash_password
from .config import get_settings
from .db import SessionLocal, init_db
from .models import Exam, ExamCandidate, Question, Role, User

DEMO_QUESTIONS = [
    ("Giao thức nào được dùng để truyền khung hình hai chiều thời gian thực giữa trình duyệt và server trong hệ thống?",
     ["HTTP polling", "WebSocket", "FTP", "SMTP"], 1),
    ("Mô hình YuNet dùng cho bài toán nào?", ["Phát hiện khuôn mặt", "Nhận dạng giọng nói", "Phân đoạn ảnh", "Dịch máy"], 0),
    ("F1-score là trung bình điều hòa của hai đại lượng nào?", ["Accuracy và Loss", "Precision và Recall", "TPR và FPR", "IoU và mAP"], 1),
    ("MediaPipe Hand Landmarker trả về bao nhiêu điểm mốc cho mỗi bàn tay?", ["5", "17", "21", "68"], 2),
    ("Trong COCO, lớp nào tương ứng với điện thoại di động?", ["remote", "cell phone", "laptop", "mouse"], 1),
]


def ensure_default_users() -> None:
    """Tạo 1 tài khoản giám thị từ PROCTOR_ADMIN_USER / PROCTOR_ADMIN_PASSWORD nếu chưa có giám thị nào."""
    s = get_settings()
    with SessionLocal() as db:
        if not db.query(User).filter(User.role == Role.proctor).first():
            db.add(User(username=s.admin_user, password_hash=hash_password(s.admin_password),
                        full_name="Giám thị", role=Role.proctor))
            db.commit()


def seed_demo() -> None:
    if get_settings().is_production:
        sys.exit("Từ chối tạo dữ liệu demo khi APP_ENV=production (tài khoản sv01..sv03 mật khẩu yếu).")
    init_db()
    ensure_default_users()
    with SessionLocal() as db:
        proctor = db.query(User).filter(User.role == Role.proctor).first()
        cands = []
        for i in range(1, 4):
            uname = f"sv{i:02d}"
            u = db.query(User).filter_by(username=uname).first()
            if not u:
                u = User(username=uname, password_hash=hash_password("123456"), full_name=f"Sinh viên {i:02d}", role=Role.candidate)
                db.add(u)
            cands.append(u)
        db.flush()
        if not db.query(Exam).filter_by(title="Ca thi demo").first():
            e = Exam(title="Ca thi demo", description="Bài trắc nghiệm mẫu để thử hệ thống giám sát",
                     duration_min=20, require_side_camera=True, created_by=proctor.id)
            for i, (t, opts, c) in enumerate(DEMO_QUESTIONS):
                e.questions.append(Question(order=i, text=t, options=opts, correct_index=c))
            for u in cands:
                e.candidates.append(ExamCandidate(user_id=u.id))
            db.add(e)
        db.commit()
    print("Đã tạo: giám thị giamthi/giamthi123, thí sinh sv01..sv03/123456, 'Ca thi demo'")


if __name__ == "__main__":
    seed_demo()
