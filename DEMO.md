# Chạy demo (FE + BE + DB + tunnel)

Các lệnh chạy trong **PowerShell**, từ thư mục gốc repo `d:\CODE\multicam-proctoring`.
Cách chính là Docker + Cloudflare Tunnel; cách dự phòng (không Docker) ở mục 5.

## 0. Chuẩn bị (một lần)

- Cài **Docker Desktop**, mở lên và chờ biểu tượng chuyển xanh.
- `cloudflared.exe` đã có ở `C:\Users\Admin\.local\bin\`.
  Máy khác thì tải bản `cloudflared-windows-amd64.exe` từ GitHub của Cloudflare.
- Tạo file `.env` ở thư mục gốc repo, có ít nhất 3 dòng:
  ```
  HOST_LAN_IP=192.168.0.102
  POSTGRES_PASSWORD=dat-mat-khau-db
  SECRET_KEY=chuoi-ngau-nhien-dai
  ```
  - `HOST_LAN_IP` là IP LAN của máy, xem bằng `ipconfig`.
  - Đặt `POSTGRES_PASSWORD` **trước lần chạy đầu tiên**. Đổi sau đó sẽ không kết nối được database.

## 1. Mở tunnel (để có HTTPS thật cho điện thoại)

Mở **cửa sổ PowerShell thứ nhất** và để nguyên cửa sổ này:

```powershell
& "$HOME\.local\bin\cloudflared.exe" tunnel --no-autoupdate --url https://localhost:8443 --no-tls-verify
```

Trong log có dòng dạng `https://abc-xyz.trycloudflare.com`. **Copy địa chỉ đó lại.**
Mỗi lần chạy lệnh, địa chỉ sẽ khác.

## 2. Chạy database, backend và frontend

Mở **cửa sổ PowerShell thứ hai**, thay `<địa-chỉ-tunnel>` bằng địa chỉ vừa copy:

```powershell
$env:PUBLIC_BASE_URL = "https://<địa-chỉ-tunnel>.trycloudflare.com"   # để mã QR trỏ vào tunnel
docker compose up -d --build
```

Lệnh này khởi động 2 container:
- `db`: PostgreSQL.
- `proctor`: backend FastAPI + CV, phục vụ luôn frontend React đã build trong image.

Lần đầu build mất vài phút. Những lần sau, nếu không sửa code thì gần như chạy ngay.

Kiểm tra:

```powershell
docker compose ps                              # db: healthy, proctor: Up
curl.exe -sk https://localhost:8443/api/system/info   # phải có "models_ready":true (chờ ~10-20 s)
```

## 3. Demo

Trên **máy tính**, mở đúng địa chỉ tunnel, **không mở localhost**.

| Vai trò | Tài khoản | Ở đâu |
|---|---|---|
| Giám thị | `giamthi` / `giamthi123` | Tab 1: Ca thi → **Giám sát** |
| Thí sinh | `sv01` / `123456` (hoặc sv02, sv03) | Tab 2 (nên mở cửa sổ ẩn danh) |
| Camera phụ | — | Điện thoại quét mã QR ở bước kiểm tra thiết bị |

Kịch bản trình bày gợi ý:
1. Giám thị tạo ca thi, thêm câu hỏi, tick thí sinh và bấm **Lưu danh sách**.
2. Thí sinh đăng nhập, đồng ý, xác thực khuôn mặt, đo tiếng ồn, rồi quét QR bằng điện thoại.
3. Bắt đầu làm bài. Thử các hành vi: cầm điện thoại, quay đi chỗ khác, rời khỏi chỗ, để người thứ hai vào khung hình.
4. Bên giám thị, đèn chuyển 🟡 hoặc 🔴 và cảnh báo hiện ở cột phải.
5. Mở chi tiết lượt thi, xem clip bằng chứng, rồi bấm **Xác nhận** hoặc **Bác bỏ**. Duyệt hết thì đèn về 🟢.

Muốn có thí sinh giả lập phát video sẵn (không cần người thật), chạy từ thư mục `backend/`:

```powershell
.venv\Scripts\python -X utf8 scripts\simulate_client.py --user sv03 --main a.mp4 --side b.mp4 --loop
```

## 4. Dừng

```powershell
docker compose down        # dừng container, GIỮ dữ liệu
# Ctrl+C ở cửa sổ tunnel
```

`docker compose down -v` sẽ **xoá toàn bộ dữ liệu**, gồm database và bằng chứng. Chỉ dùng khi muốn làm lại từ đầu.

## 5. Dự phòng: chạy không cần Docker

**Backend** (cửa sổ 1, thư mục `backend/`). Chế độ này dùng SQLite `backend/data/proctor.db`:

```powershell
cd backend
.venv\Scripts\python -m app.seed       # tạo tài khoản mẫu (chạy lại cũng không sao)
$env:PROCTOR_PUBLIC_BASE_URL = "https://<địa-chỉ-tunnel>.trycloudflare.com"
.venv\Scripts\python run.py            # HTTPS :8443, phục vụ luôn frontend/dist
```

**Frontend.** Chỉ cần build lại khi có sửa code trong `frontend/src`:

```powershell
cd frontend
npm run build                          # ra frontend/dist, backend tự phục vụ
# hoặc chạy chế độ dev, sửa code thấy ngay: npm run dev   -> https://localhost:5173
```

**Tunnel:** dùng đúng lệnh ở mục 1.

**Không có Internet:** bỏ tunnel. Máy tính mở `https://localhost:8443`, điện thoại mở `https://<HOST_LAN_IP>:8443`.
Điện thoại sẽ cảnh báo chứng chỉ tự ký, và iPhone thường không mở được camera trong trường hợp này.

## 6. Sự cố hay gặp

| Hiện tượng | Cách xử lý |
|---|---|
| `required variable HOST_LAN_IP is missing` | Thêm `HOST_LAN_IP=...` vào `.env` ở thư mục gốc |
| Điện thoại báo "không tìm thấy trang" | Tên miền tunnel mới cần 30-60 giây để phân giải, đợi rồi tải lại |
| Mã QR trỏ về IP LAN, không phải tunnel | Quên đặt `$env:PUBLIC_BASE_URL` trước `docker compose up`; đặt lại rồi chạy lại lệnh `up` |
| Thí sinh không thấy ca thi | Giám thị chưa tick thí sinh và bấm **Lưu danh sách**; thí sinh tải lại trang (F5) |
| `Could not start video source` | Ứng dụng khác đang giữ webcam (Zoom, OBS, tab khác); đóng hẳn trình duyệt rồi mở lại |
| Container `proctor` bị `Restarting`, log có `password authentication failed` | Đã đổi `POSTGRES_PASSWORD` sau khi tạo DB. Chạy `docker compose exec db sh -c 'psql -U proctor -c "ALTER USER proctor PASSWORD '"'"'$POSTGRES_PASSWORD'"'"'"'` rồi `docker compose restart proctor` |
| Cổng 8443 bị chiếm | Còn `run.py` chạy ngoài Docker; tắt nó đi |
| Xem log | `docker compose logs -f proctor` |
| Xem database | `docker compose exec db psql -U proctor` |
