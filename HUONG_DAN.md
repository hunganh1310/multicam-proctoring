# Hướng dẫn chạy thử và triển khai

Ba cách chạy hệ thống, chọn theo mục đích:

| Chế độ | Dùng khi | Điện thoại làm camera phụ | Tệp cấu hình |
|---|---|---|---|
| **A. Local** (Python + Node trên Windows) | Phát triển, thử nhanh, quay dữ liệu đánh giá | Được, nếu cùng Wi-Fi (HTTPS tự ký) | biến môi trường `PROCTOR_*` |
| **B. Demo LAN** (Docker) | Demo trên một máy bất kỳ có Docker | Được, nếu cùng Wi-Fi (HTTPS tự ký) | `docker-compose.yml` + `.env` |
| **C. Production** (AWS EC2 Hà Nội + Vercel) | Thi thật tại nhà qua Internet, bảo vệ đồ án | Được, ở mọi mạng (HTTPS hợp lệ) | `docker-compose.prod.yml` + `.env` |

Tài khoản demo (chế độ A, B): giám thị `giamthi / giamthi123`, thí sinh `sv01`…`sv03 / 123456`.
Production không tạo tài khoản demo, chỉ tạo một tài khoản giám thị lấy từ `.env`.

---

## A. Chạy local trên Windows

### A1. Cài đặt lần đầu

Cần có: [uv](https://docs.astral.sh/uv/) (dùng để cài Python 3.11) và Node.js 20 trở lên.

```powershell
cd backend
uv python install 3.11
uv venv --python 3.11 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements-dev.txt
.venv\Scripts\python scripts\download_models.py   # 5 mô hình: YuNet, SFace, Face/Hand Landmarker, YOLO11n
.venv\Scripts\python -m app.seed                  # giám thị, 3 thí sinh, ca thi mẫu

cd ..\frontend
npm install
npm run build                                     # ra frontend\dist, backend phục vụ trực tiếp
```

### A2. Khởi động

Mọi lệnh dưới đây chạy trong thư mục `backend\`.

```powershell
# Chỉ dùng trên chính máy này (trình duyệt cho phép mở webcam trên localhost)
.venv\Scripts\python run.py --http 8000          # -> http://localhost:8000

# Có dùng điện thoại: bắt buộc HTTPS (tự sinh chứng chỉ tự ký, in ra địa chỉ LAN)
.venv\Scripts\python run.py                      # -> https://localhost:8443 và https://<IP-LAN>:8443
```

- Điện thoại phải **cùng mạng Wi-Fi** với máy tính. Nếu Windows Firewall hỏi, cho phép Python trên
  **mạng Private**.
- `run.py` tự tạo một **CA nội bộ** (`backend/certs/ca.pem`) lần đầu, rồi dùng CA này ký chứng chỉ server.
  Khi IP LAN đổi (đổi Wi-Fi), chứng chỉ server được ký lại nhưng **CA giữ nguyên**, nên điện thoại chỉ phải
  cài CA **một lần** (xem [A2b](#a2b-cài-ca-nội-bộ-lên-điện-thoại-một-lần)). Nếu không muốn cài CA, Android có
  thể bấm *Nâng cao → Tiếp tục*; còn iPhone thường vẫn chặn kết nối camera.
- Ở chế độ dev, `PROCTOR_SEB_ENFORCE` mặc định là `false`, nên thí sinh thi được bằng trình duyệt thường,
  không cần Safe Exam Browser.
- Sửa giao diện có hot-reload: để backend chạy ở :8443, mở thêm `cd frontend; npm run dev`
  (https://localhost:5173, tự proxy `/api` và `/ws` sang :8443).

### A2b. Cài CA nội bộ lên điện thoại (một lần)

Khi `run.py` khởi động, nó in ra dòng `Cài CA lên điện thoại (một lần): https://<IP-LAN>:8443/api/system/ca.cer`.

**iPhone / iPad** (bắt buộc dùng **Safari**):
1. Mở link `…/api/system/ca.cer` ở trên. Lần này Safari vẫn cảnh báo chứng chỉ: bấm *Show Details →
   visit this website → Visit Website*.
2. Safari hỏi *"This website is trying to download a configuration profile"*: chọn **Allow**.
3. Vào **Settings → General → VPN & Device Management** (hoặc mục *Profile Downloaded* ngay đầu trang
   Settings) → chọn *Proctoring Local CA* → **Install** → nhập mã máy → **Install**.
4. **Bắt buộc, hay bị quên:** vào **Settings → General → About → Certificate Trust Settings**, bật công tắc
   **Proctoring Local CA** → *Continue*.
5. Đóng hẳn Safari (vuốt bỏ khỏi đa nhiệm), sau đó quét lại mã QR: trang mở ra không còn cảnh báo.

**Android**: tải link `ca.cer` → **Settings → Security → Encryption & credentials → Install a certificate →
CA certificate** → chọn file vừa tải. Tên mục có thể khác nhau tùy hãng; tìm "Cài chứng chỉ CA".

**Máy tính (tùy chọn, để Edge/Chrome hết cảnh báo):** nhấp đúp `backend\certs\ca.cer` → *Install
Certificate* → *Current User* → *Place all certificates in the following store* → **Trusted Root
Certification Authorities**.

An toàn:
- CA bị giới hạn chỉ ký được cho `localhost` và IP nội bộ (192.168.x, 10.x, 172.16–31.x), nên không dùng
  được để giả mạo website thật.
- Dù vậy, **không chia sẻ `ca-key.pem`**. Xong đồ án thì gỡ profile trên điện thoại.
- `python scripts\gen_cert.py --new-ca` tạo CA mới. Sau đó phải cài lại CA trên mọi thiết bị.

### A3. Thử một lượt thi đầy đủ

1. Cửa sổ 1 (giám thị): đăng nhập `giamthi`, mở trang `/proctor`, kiểm tra có ca thi mẫu và thí sinh sv01.
2. Cửa sổ 2 (cửa sổ ẩn danh, thí sinh): đăng nhập `sv01`, rồi đi lần lượt các bước: đồng ý thu hình/thu âm →
   chụp xác thực khuôn mặt → kiểm tra webcam và micro → quét QR bằng điện thoại → vào làm bài.
3. Trên điện thoại: mở link QR, cho phép camera, đặt điện thoại ở cạnh bàn sao cho thấy hai tay và mặt bàn.
4. Ở cửa sổ giám thị: thấy hai camera của sv01 trực tiếp. Thử rời khỏi ghế khoảng 10 s, hoặc cầm điện thoại
   khác lên xem: phải có cảnh báo kèm ảnh/clip bằng chứng, và bấm xác nhận/bác bỏ được.
5. Thử thêm các ca: ngắt điện thoại giữa giờ, tải lại trang khi đang làm bài, để hết giờ. Đây là các ca kiểm
   thử 9–11 trong Chương 4 còn trống kết quả.

Không có điện thoại hoặc muốn thử lặp lại: dùng thí sinh giả lập phát video (cần ca thi đang mở cho sv01).

```powershell
.venv\Scripts\python -X utf8 scripts\simulate_client.py --user sv01 --main data\sim\main.mp4 --side data\sim\side.mp4
```

### A4. Kiểm tra trước khi commit

```powershell
cd backend;  .venv\Scripts\python -m pytest -q        # toàn bộ test phải pass
cd ..\frontend;  npm run build                         # không có lỗi TypeScript
```

---

## B. Demo LAN bằng Docker

```powershell
copy .env.example .env
# Sửa phần B trong .env: HOST_LAN_IP = IP LAN của máy (xem bằng ipconfig), SECRET_KEY = chuỗi ngẫu nhiên,
# POSTGRES_PASSWORD = mật khẩu CSDL (đặt trước lần chạy đầu)
docker compose up -d --build
docker compose ps            # db phải "healthy", proctor "running"
docker compose logs -f proctor
```

Stack gồm 2 container: `db` (PostgreSQL 16, image `postgres:16-alpine`) và `proctor` (backend + CV, phục vụ luôn
giao diện React đã build sẵn trong image). Mở `https://localhost:8443` (hoặc `https://<HOST_LAN_IP>:8443` từ máy
khác hay điện thoại). Lần đầu build mất vài phút vì phải tải PyTorch CPU và các mô hình.

Dữ liệu: CSDL nằm trong volume `pg-data`, ảnh/clip bằng chứng và ảnh khuôn mặt trong volume `proctor-data`.
`docker compose down -v` sẽ **xoá** cả hai volume. Xem CSDL: `docker compose exec db psql -U proctor`.
Sao lưu CSDL: `docker compose exec -T db pg_dump -U proctor proctor > backup.sql`.

Chạy local không Docker (mục A) vẫn dùng SQLite `backend/data/proctor.db`; muốn dùng Postgres thì đặt
`PROCTOR_DATABASE_URL=postgresql+psycopg://user:pass@host:5432/db`. Dữ liệu cũ trong SQLite không tự chuyển sang
Postgres (container tự tạo tài khoản demo bằng `app.seed`).

---

## C. Triển khai production (AWS EC2 Local Zone Hà Nội + Vercel)

Sơ đồ: trình duyệt tải giao diện tĩnh từ **Vercel** (`https://<tên>.vercel.app`), sau đó gọi API và WebSocket
thẳng tới **Caddy** trên EC2 (`https://<EIP>.sslip.io`, chứng chỉ Let's Encrypt tự động). Caddy chuyển tiếp
vào backend ở cổng 8000; cổng này chỉ mở trong mạng Docker.

Thứ tự bắt buộc: dựng EC2 trước (để có tên miền API), rồi Vercel (để có tên miền giao diện), rồi quay lại
điền tên miền giao diện vào `.env` của server.

### C1. Hạ tầng AWS (làm một lần)

1. Region **Singapore (ap-southeast-1)** → *EC2 → Zones* → bật (opt-in) Local Zone **`ap-southeast-1-han-1`**.
2. VPC: tạo subnet thuộc vùng `ap-southeast-1-han-1a`, route table có đường `0.0.0.0/0` ra Internet Gateway.
3. Security Group: mở cổng **80, 443** cho `0.0.0.0/0`; mở cổng **22** chỉ cho IP của bạn.
4. Tạo máy ảo **Ubuntu 24.04**, dòng tối ưu tính toán **C** (nếu Local Zone không có dòng C thì dùng dòng M).
   **Không dùng dòng T**: pipeline chạy CPU liên tục nên dòng T sẽ bị hạ hiệu năng. Ổ EBS khoảng 50 GB.
5. Cấp phát **Elastic IP** từ *network border group* của Local Zone Hà Nội và gắn vào máy ảo. Tên miền API
   là EIP với dấu chấm đổi thành gạch nối, cộng hậu tố sslip.io. Ví dụ `13.250.1.2` → `13-250-1-2.sslip.io`.
6. *Data Lifecycle Manager*: đặt lịch snapshot EBS hằng ngày, giữ 7 bản.

Các tên dịch vụ, loại máy có sẵn và giá ở Local Zone thay đổi theo thời gian, nên hãy kiểm tra trên AWS
Console lúc tạo.

### C2. Cài máy chủ

```bash
ssh ubuntu@<EIP>
sudo apt update && sudo apt -y upgrade && sudo apt -y install unattended-upgrades git sqlite3
curl -fsSL https://get.docker.com | sudo sh          # Docker Engine + Compose plugin
sudo usermod -aG docker $USER && exit                 # đăng xuất rồi ssh lại để nhận nhóm docker

sudo mkdir -p /srv/thi/data && sudo chown -R $USER /srv/thi
git clone <url-repo> /srv/thi/app
cd /srv/thi/app
cp .env.example .env && nano .env                     # điền phần A (xem bảng dưới); KHÔNG commit .env
```

| Biến trong `.env` | Giá trị |
|---|---|
| `API_DOMAIN` | `13-250-1-2.sslip.io` (theo EIP) |
| `PROCTOR_SECRET_KEY` | kết quả của `openssl rand -hex 32` |
| `PROCTOR_ADMIN_USER` / `PROCTOR_ADMIN_PASSWORD` | tài khoản giám thị; dùng mật khẩu mạnh |
| `PROCTOR_API_PUBLIC_URL` | `https://<API_DOMAIN>` |
| `PROCTOR_CORS_ORIGINS`, `PROCTOR_PUBLIC_BASE_URL` | `https://<tên>.vercel.app` (tạm điền tên dự kiến, sửa lại ở bước C4) |
| `PROCTOR_SEB_ENFORCE` | `true` khi thi thật; `false` nếu muốn thử bằng trình duyệt thường |

### C3. Khởi động backend

```bash
cd /srv/thi/app
./deploy/deploy.sh
```

Script này lần lượt:
1. kiểm tra `.env` (từ chối chạy nếu biến bắt buộc còn trống hoặc còn chữ `thay-bang`);
2. `git pull`;
3. `docker compose -f docker-compose.prod.yml up -d --build`;
4. chờ healthcheck (tối đa 180 s; lần đầu nạp mô hình mất vài chục giây);
5. gọi thử `https://<API_DOMAIN>/api/health`.

Lần đầu Caddy cần thêm ít phút để xin chứng chỉ. **Đừng xoá volume `caddy_data`**, nếu không sẽ phải xin lại
chứng chỉ và dễ chạm giới hạn cấp của Let's Encrypt.

### C4. Giao diện trên Vercel

1. Vercel → *Add New Project* → chọn repo, **Root Directory = `frontend`**, Framework = Vite.
   `vercel.json` đã cấu hình sẵn lệnh build và chuyển hướng cho ứng dụng một trang.
2. *Environment Variables*: `VITE_API_BASE = https://<API_DOMAIN>`, sau đó Deploy. Biến này được nhúng vào lúc
   build, nên **đổi biến thì phải deploy lại**.
3. Lấy tên miền thật `https://<tên>.vercel.app`, điền vào `PROCTOR_CORS_ORIGINS` và `PROCTOR_PUBLIC_BASE_URL`
   trong `.env` trên server, rồi chạy lại `./deploy/deploy.sh --no-pull`.

### C5. Kiểm tra trước ca thi

- [ ] Máy ảo đang chạy; `curl https://<API_DOMAIN>/api/health` trả về OK.
- [ ] Mở `https://<tên>.vercel.app` trên điện thoại dùng **4G**: không có cảnh báo chứng chỉ, đăng nhập được.
- [ ] Giám thị: tạo ca thi, thêm câu hỏi và thí sinh, **tải file `.seb`** trong trang sửa ca thi để gửi cho
      thí sinh.
- [ ] Thử một thí sinh đi đủ quy trình: mở file `.seb` → xác thực khuôn mặt → webcam, micro → quét QR điện
      thoại → làm bài; giám thị thấy hai camera và cảnh báo.
- [ ] Có snapshot EBS mới nhất.

### C6. Vận hành

```bash
cd /srv/thi/app
./deploy/deploy.sh                                       # cập nhật code mới (git pull + build lại)
docker compose -f docker-compose.prod.yml logs -f backend   # xem log (caddy: thay backend bằng caddy)
docker compose -f docker-compose.prod.yml ps                # trạng thái, healthcheck
./deploy/backup.sh                                       # sao lưu CSDL vào /srv/thi/backups (giữ 7 bản)
crontab -e   # thêm dòng: 30 2 * * * /srv/thi/app/deploy/backup.sh >> /srv/thi/backups/backup.log 2>&1
```

- Dữ liệu nằm ở `/srv/thi/data` (CSDL `proctor.db`, ảnh/clip bằng chứng, bản ghi thô). Bằng chứng tự xoá sau
  `PROCTOR_EVIDENCE_RETENTION_DAYS` ngày.
- Khi không có ca thi thì **Stop** máy ảo để tiết kiệm chi phí. EIP vẫn giữ nguyên nên tên miền không đổi.
  Lưu ý: EIP không gắn vào máy đang chạy vẫn bị tính phí nhỏ, và ổ EBS vẫn tính phí khi máy dừng.

---

## Xử lý sự cố

| Triệu chứng | Nguyên nhân thường gặp → cách xử lý |
|---|---|
| `No Python at '...uv\python\cpython-3.11...'` khi chạy `.venv\Scripts\python` | Bản Python mà uv quản lý đã bị xoá → chạy `uv python install 3.11`, venv sẽ dùng lại được |
| Chữ tiếng Việt bị lỗi hoặc `UnicodeEncodeError` trên console | Script chạy ngoài package → thêm `python -X utf8` |
| Điện thoại không mở được link QR | Khác mạng Wi-Fi; firewall chặn cổng 8443; đang chạy `--http` (điện thoại bắt buộc HTTPS) |
| iPhone báo lỗi chứng chỉ, hoặc trang mở được nhưng camera không kết nối | Chưa cài CA, hoặc cài rồi nhưng **chưa bật Full Trust** trong *Certificate Trust Settings* (xem A2b) |
| Chứng chỉ báo sai tên sau khi đổi Wi-Fi | Khởi động lại `run.py`: nó tự ký lại chứng chỉ cho IP mới. Hoặc chạy `scripts\gen_cert.py` |
| Trình duyệt máy tính báo "Could not start video source" | Webcam bị chương trình/tab khác giữ, hoặc trình duyệt treo bộ quay video (thoát hẳn trình duyệt, kể cả chạy ngầm, rồi mở lại) |
| Điện thoại mở được trang nhưng không bật được camera | Chưa chấp nhận chứng chỉ tự ký; trình duyệt chặn quyền camera (vào cài đặt site để cho phép) |
| Thí sinh bị yêu cầu dùng Safe Exam Browser | `PROCTOR_SEB_ENFORCE=true` → đặt `false` để thử, hoặc mở bằng file `.seb` mới nhất |
| `deploy.sh`: "biến chưa đặt hoặc còn giá trị mẫu" | Sửa `.env` theo tên biến được in ra |
| Backend không healthy | Đọc 200 dòng log mà script in ra; thường do thiếu `PROCTOR_SECRET_KEY`/`PROCTOR_ADMIN_PASSWORD` hoặc thiếu RAM |
| Không truy cập được `https://<API_DOMAIN>` | Security Group chưa mở cổng 80/443; EIP chưa gắn vào máy; xem `logs caddy` |
| Giao diện Vercel báo lỗi CORS hoặc không kết nối WebSocket | `PROCTOR_CORS_ORIGINS` sai tên miền; `VITE_API_BASE` sai hoặc đổi xong chưa deploy lại |
| Cảnh báo đến chậm, FPS thấp | CPU yếu hoặc dùng máy dòng T → tăng `PROCTOR_YOLO_EVERY`, giảm `PROCTOR_PIPELINE_HZ`, hoặc đổi loại máy |

---

## Ghi chú cho việc quay dữ liệu đánh giá (làm sau)

- Nên quay ở **chế độ A** (`run.py`, HTTPS :8443): bản ghi lưu thẳng vào `backend\data\recordings\`, không phải
  chép từ server về.
- Tạo ca thi có tick **"Ghi toàn bộ khung hình"**, rồi quay theo kịch bản trong
  [backend/eval/kich_ban/README.md](backend/eval/kich_ban/README.md)
  (`python -X utf8 -m eval.kich_ban cue s01` để máy đọc lời nhắc).
- Nếu quay trên production: bản ghi nằm ở `/srv/thi/data/recordings/` trên EC2. Chép về bằng
  `scp -r ubuntu@<EIP>:/srv/thi/data/recordings/attempt_... backend/data/recordings/`.
