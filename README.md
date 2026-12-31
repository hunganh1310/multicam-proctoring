# Multi-camera Online Exam Proctoring

**Hệ thống thi trực tuyến giám sát thí sinh bằng nhiều camera, ứng dụng thị giác máy tính để phát
hiện hành vi gian lận** – Đồ án tốt nghiệp, Trường CNTT&TT, Đại học Bách khoa Hà Nội.

- Thí sinh: đăng nhập → kết nối webcam + camera phụ (điện thoại quét QR, hoặc webcam thứ hai cắm USB) → làm bài trắc nghiệm có hẹn giờ.
- Giám thị: tạo ca thi/câu hỏi/thí sinh, xem trực tiếp 2 camera của mọi thí sinh, nhận cảnh báo thời gian thực,
  xem ảnh/clip bằng chứng, xác nhận hoặc bác bỏ, tạm dừng / tiếp tục / kết thúc bài thi của từng thí sinh.
- Bài thi tự tạm dừng khi mất webcam, camera phụ hoặc micro; giám thị bấm tiếp tục thì thí sinh mới làm bài tiếp.
- Pipeline CV: YuNet + SFace (phát hiện/xác thực mặt), MediaPipe Face Landmarker (tư thế đầu),
  MediaPipe Hand Landmarker (cử chỉ tay), YOLO11n (người, điện thoại, sách).
- Risk engine: máy trạng thái theo thời gian, kết hợp hai góc camera (xác nhận / phản bác) để giảm báo động nhầm.

## Kiến trúc

```
 Trình duyệt thí sinh ─┐  WebSocket (JPEG + timestamp đã đồng bộ đồng hồ)
 Điện thoại (QR) ──────┤──────────────► FastAPI ──► Ring buffer / camera ──► Đồng bộ khung hình
                       │                   │                                      │
                       │                   │                         Pipeline CV (theo tần suất từng module)
                       │                   │                                      │
 Trình duyệt giám thị ◄┘◄── cảnh báo, ảnh trực tiếp ◄── Risk engine (luật + kết hợp 2 góc) ──► SQLite + bằng chứng
```

| Thư mục | Nội dung |
|---|---|
| `backend/app/streaming` | khung hình, ring buffer, đồng bộ đa camera, processor từng lượt thi, hub WebSocket |
| `backend/app/cv` | các module CV và suy diễn đặc trưng hành vi |
| `backend/app/risk` | luật từng hành vi, risk engine kết hợp đa góc nhìn |
| `backend/app/evidence` | lưu ảnh/clip bằng chứng, ghi dữ liệu thô |
| `backend/eval` | phát lại offline, chấm P/R/F1, 1 vs 2 camera, hiệu năng → bảng LaTeX |
| `backend/scripts` | tải mô hình, sinh chứng chỉ, thí sinh giả lập, fine-tune YOLO |
| `frontend/` | React + Vite (thí sinh, điện thoại, giám thị) |
| `report/` | quyển đồ án LaTeX (mẫu SOICT) |

## Bản đang chạy

| Thành phần | Nơi chạy |
|---|---|
| Giao diện | Vercel: <https://multicam-proctoring-frontend.vercel.app> |
| API, WebSocket, nhận diện | AWS EC2 tại Hà Nội, sau Caddy (HTTPS tự động) |

Máy chủ chỉ bật khi cần, nên có lúc trang mở được nhưng không đăng nhập được.
Cấu hình máy chủ: `docker-compose.prod.yml`, `deploy/`, `.env.example`.

## Chạy trên máy cá nhân (Windows)

Yêu cầu: Python 3.11, Node 20+. (Có `uv` thì cài Python bằng `uv python install 3.11`.)

```powershell
cd backend
uv venv --python 3.11 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements-dev.txt
.venv\Scripts\python scripts\download_models.py
.venv\Scripts\python -m app.seed            # giám thị giamthi/giamthi123, thí sinh sv01..sv03/123456
cd ..\frontend
npm install
npm run build
cd ..\backend
.venv\Scripts\python run.py                 # https://localhost:8443  (in ra địa chỉ LAN cho điện thoại)
```

- Điện thoại phải **cùng mạng Wi-Fi** với máy tính. Lần đầu mở link QR, chọn "Nâng cao → Tiếp tục" để chấp nhận
  chứng chỉ tự ký (trình duyệt chỉ cho mở camera trên HTTPS). Nếu Windows Firewall hỏi, cho phép Python ở mạng Private.
- `python run.py --http 8000`: chế độ HTTP chỉ dùng trên chính máy này (localhost được phép mở webcam), tiện khi phát triển.
- Phát triển frontend có hot-reload: `npm run dev` (https://localhost:5173, proxy sang backend :8443).
- Không dùng điện thoại? Ở bước kiểm tra trước giờ thi, chọn **Webcam USB cắm vào máy tính** rồi chọn webcam thứ hai.
- Không có camera nào? Dùng thí sinh giả lập phát video: `python scripts/simulate_client.py --user sv01 --main a.mp4 --side b.mp4`.
- GPU: đặt `PROCTOR_DEVICE=cuda:0` (cần cài PyTorch bản CUDA) để YOLO chạy trên GPU.

## Cấu hình chính (biến môi trường `PROCTOR_*`)

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `PROCTOR_PIPELINE_HZ` | 5 | số vòng xử lý/giây cho mỗi thí sinh |
| `PROCTOR_YOLO_EVERY` | 3 | chạy YOLO mỗi N vòng (các module khác mỗi vòng) |
| `PROCTOR_VERIFY_INTERVAL_S` | 20 | chu kỳ xác thực lại khuôn mặt |
| `PROCTOR_VERIFY_THRESHOLD` | 0.363 | ngưỡng cosine SFace |
| `PROCTOR_SYNC_TOLERANCE_MS` | nửa chu kỳ (100) | lệch tối đa khi ghép khung 2 camera |
| `PROCTOR_YOLO_MODEL` | yolo11n.pt | đổi sang mô hình đã fine-tune |
| `PROCTOR_DEVICE_LOST_PAUSE_S` | 5 | rút camera, đóng trang camera hoặc mất micro quá số giây này thì tự tạm dừng bài thi |
| `PROCTOR_NETWORK_LOST_PAUSE_S` | 15 | như trên khi rớt mạng |
| `PROCTOR_PUBLIC_BASE_URL` | tự phát hiện | URL điện thoại dùng (mã QR) |

Ngưỡng thời gian của từng hành vi nằm trong `backend/app/risk/rules.py`.

## Kiểm thử và đánh giá

```powershell
cd backend
.venv\Scripts\python -m pytest -q
```

Quy trình thu bộ video thử nghiệm, gán nhãn và sinh số liệu cho báo cáo: xem [backend/eval/README.md](backend/eval/README.md).
