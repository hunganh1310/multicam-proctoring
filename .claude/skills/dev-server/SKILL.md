---
name: dev-server
description: Khởi động / khởi động lại backend (HTTPS :8443 hoặc HTTP :8000) và frontend của hệ thống thi giám sát, chạy thí sinh giả lập phát video, mở giao diện giám thị để xem. Dùng khi cần chạy app, demo, hoặc xem một thay đổi hoạt động thật.
---

Tất cả lệnh backend chạy trong `backend/`, Python là `.venv/Scripts/python`.

## 1. Chuẩn bị (chỉ khi thiếu)
- Mô hình: `backend/models/` phải có `face_detection_yunet_*.onnx`, `face_recognition_sface_*.onnx`, `face_landmarker.task`, `hand_landmarker.task`, `yolo11n.pt` → nếu thiếu: `.venv/Scripts/python scripts/download_models.py`.
- Frontend build: nếu `frontend/dist` không có hoặc đã sửa `frontend/src` → `cd frontend && npm run build`.
- Dữ liệu mẫu: `.venv/Scripts/python -m app.seed` (an toàn khi chạy lại).

## 2. Chạy server (luôn chạy nền, không chặn phiên)
- Kiểm tra đã chạy: `curl -sk https://localhost:8443/api/time` (hoặc `http://localhost:8000/api/time`).
- HTTPS (điện thoại trong LAN cần cái này): `PYTHONUNBUFFERED=1 .venv/Scripts/python run.py > data/server.log 2>&1` — in địa chỉ LAN cho QR.
- HTTP chỉ localhost (để xem bằng trình duyệt tích hợp, vốn từ chối cert tự ký): `.venv/Scripts/python run.py --http 8000`.
- Đổi code backend → phải dừng tiến trình cũ rồi chạy lại (không có auto-reload). Mô hình nạp ở luồng nền ~vài giây sau khi khởi động.
- Dev frontend có hot-reload: `cd frontend && npm run dev` → https://localhost:5173 (proxy sang 8443).

## 3. Thí sinh giả lập
```bash
.venv/Scripts/python -X utf8 scripts/simulate_client.py --user sv01 --main path/main.mp4 --side path/side.mp4 [--side-offset 0.3] [--fps 8] [--duration 60] [--loop] [--submit]
```
`--main 0` dùng webcam thật. Script tự đăng nhập, mở lượt thi, xác thực mặt (tự đăng ký ảnh nếu chưa có), stream 2 camera qua WS và chờ camera kết nối rồi bấm bắt đầu. Lượt đã nộp không mở lại — dùng sv02/sv03 hoặc tạo ca thi mới.

## 4. Xem kết quả
- Giám thị: đăng nhập `giamthi/giamthi123` → `/proctor` → ca thi → "Giám sát" (`/monitor`) hoặc chi tiết lượt thi (`/proctor/attempt/{id}`).
- Log: `backend/data/server.log`; bằng chứng: `backend/data/evidence/`.
- Điện thoại thật: cùng Wi-Fi, quét QR trên màn hình kiểm tra thiết bị của thí sinh, chấp nhận cert tự ký; Windows Firewall phải cho phép Python trên mạng Private.
