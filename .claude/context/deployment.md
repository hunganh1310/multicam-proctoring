# Triển khai (deployment.md)

Đã triển khai xong. File này ghi quyết định và lý do; lệnh vận hành hằng ngày (SSH, cập nhật, bật/tắt máy) nằm ở `run.md` (gốc repo, gitignore, chỉ có trên máy người dùng). Hướng dẫn cài từ đầu là `DEPLOY.md` cũ, đã xoá, xem lại bằng `git show 7ab0535:DEPLOY.md`.

Agent `deployer` đọc file này trước khi sửa bất cứ gì liên quan đến Docker, Caddy, Vercel hay server.

## 1. Phương án đã chốt

**Frontend (React tĩnh) trên Vercel (`<tên>.vercel.app`) + Backend trên AWS EC2 ở Local Zone Hà Nội `ap-southeast-1-han-1a` (Docker Compose + Caddy, HTTPS Let's Encrypt cho tên miền `<EIP-có-gạch>.sslip.io`).**

Lý do:
- Thí sinh thi tại nhà (mô hình tổ chức thi chứng chỉ kiểu AWS, CCNA...) nên hệ thống phải truy cập được từ Internet, chạy ổn định, không phụ thuộc laptop cá nhân.
- Người dùng chọn tên miền `vercel.app` (miễn phí). Tên miền này chỉ trỏ được về hạ tầng Vercel, không trỏ được về EC2, và Vercel **không** proxy được WebSocket cũng như không chạy được backend Python/CV. Vì vậy chỉ frontend tĩnh nằm trên Vercel; backend có tên miền riêng miễn phí `sslip.io` (tự phân giải `1-2-3-4.sslip.io` → `1.2.3.4`) để Caddy xin được chứng chỉ thật. Khi có tên miền riêng chỉ cần đổi biến `API_DOMAIN`.
- Frontend chỉ là file tĩnh, không chứa dữ liệu cá nhân; video, ảnh, DB đều nằm trên EC2 tại Hà Nội.
- CV chạy trên CPU liên tục suốt ca thi: dòng C (tối ưu tính toán), không dùng t2/t3 (burstable).
- Local Zone Hà Nội: độ trễ thấp cho thí sinh trong nước; dữ liệu (EC2, EBS, snapshot) nằm tại Việt Nam, phù hợp Luật Bảo vệ dữ liệu cá nhân 2025.
- Dùng credit AWS; chỉ bật máy khi cần.
- Caddy tự xin, tự gia hạn chứng chỉ, tự proxy WebSocket.

Các phương án đã loại:
| Phương án | Vì sao không chọn |
|---|---|
| Toàn bộ trên Vercel | Serverless không chạy CV nặng, không giữ kết nối WebSocket, không có ổ đĩa lưu bằng chứng |
| Vercel rewrite `/api` → EC2 | Rewrite không hỗ trợ WebSocket; video đi vòng qua Vercel làm tăng độ trễ |
| Render | Gói Free không chạy nổi CV, ổ đĩa mất khi khởi động lại, ngủ sau 15 phút; gói đủ CPU đắt, server ở nước ngoài |
| Supabase | Không chạy được backend Python (Edge Functions 256 MB RAM, 2 giây CPU) |
| EC2 Singapore t2/t3 | Burstable, bị giảm CPU khi tải kéo dài; dữ liệu ra nước ngoài |
| Máy ở nhà + Cloudflare Tunnel | Phụ thuộc điện/mạng ở nhà; tăng độ trễ luồng video |
| VPS trong nước | Phương án dự phòng tốt; cấu hình giống hệt, chỉ khác bước tạo máy |

## 2. Thông số

<!-- TODO: điền sau khi tạo -->
| Mục | Giá trị |
|---|---|
| Region / Local Zone | `ap-southeast-1` / `ap-southeast-1-han-1a` (network border group `ap-southeast-1-han-1`) |
| Instance | Mục tiêu `c7i.xlarge` (4 vCPU, 8 GiB). **Local Zone chỉ có một số dòng máy** — kiểm tra trong console khi tạo; nếu không có C7i thì chọn dòng C/M mới nhất có sẵn (vd C6i, M6i), không chọn T. Chỉnh lại sau khi đo tải (mục 7) |
| OS | Ubuntu 24.04 LTS |
| Ổ đĩa | EBS gp3 50 GB (Local Zone có thể chỉ hỗ trợ gp2 — chọn loại có sẵn) |
| Elastic IP | ... |
| API_DOMAIN | `<EIP thay . bằng ->.sslip.io`, vd `13-250-1-2.sslip.io` |
| FRONTEND_ORIGIN | `https://<tên>.vercel.app` |

## 3. Kiến trúc

```
Thí sinh (SEB trên PC)   ─┐  tải trang tĩnh   ┌─► Vercel CDN: https://<tên>.vercel.app   (frontend/dist)
Điện thoại (quét QR)     ─┤──────────────────┘
Giám thị (trình duyệt)   ─┘  API + WSS (video) ──► Caddy :443  https://<API_DOMAIN>
                                                     │  HTTP/WS, mạng Docker nội bộ
                                                     ▼
                                                  backend :8000 ── /srv/thi/data (DB, bằng chứng)
EC2 trong subnet Local Zone Hà Nội ── Security Group: 80, 443 mở; 22 chỉ IP cá nhân
EBS ── Data Lifecycle Manager: snapshot hằng ngày (lưu tại Hà Nội)
```

- Frontend gọi API theo biến build `VITE_API_BASE=https://<API_DOMAIN>`; để trống thì dùng cùng origin (chế độ dev/LAN).
- Backend cho phép CORS đúng `FRONTEND_ORIGIN` (`PROCTOR_CORS_ORIGINS`); link QR điện thoại trỏ về frontend (`PROCTOR_PUBLIC_BASE_URL=https://<tên>.vercel.app`).
- Chỉ Caddy mở 80/443. Backend không publish cổng ra máy chủ.
- Backend production chạy HTTP `0.0.0.0:8000` trong container, bật bằng `APP_ENV=production`: tắt tự sinh cert, không tạo tài khoản demo, bắt buộc secret từ `.env`, tin header `X-Forwarded-*` từ Caddy (cần cho xác thực SEB vì hash phụ thuộc URL).
- Model CV được tải vào image lúc build (`scripts/download_models.py`), không mount.

## 4. Tạo hạ tầng AWS (làm tay một lần, theo thứ tự)

1. **Tài khoản:** đăng ký AWS (cần thẻ). Nên chọn **Paid plan** ngay: vẫn nhận credit, không bị tự đóng sau 6 tháng. Bật MFA cho root, tạo IAM user quản trị dùng hằng ngày.
2. **Chống mất tiền:** AWS Budgets cảnh báo email ở các mốc $10, $30, $50 <!-- TODO: chốt mốc -->. Kiểm tra trang Credits xem credit có áp dụng cho Local Zone không.
3. **Bật Local Zone:** EC2 Console (Region Singapore) → Settings → Zones → bật `ap-southeast-1-han-1`.
4. **Mạng:** trong VPC mặc định của `ap-southeast-1`, tạo subnet mới với Availability Zone = `ap-southeast-1-han-1a`; route table có `0.0.0.0/0` → Internet Gateway.
5. **Security Group `thi-web`:** inbound 80, 443 từ `0.0.0.0/0` và `::/0`; 22 chỉ từ IP cá nhân.
6. **Key pair:** tạo key SSH, lưu `.pem` ngoài repo.
7. **EC2:** Ubuntu 24.04, loại máy theo mục 2, subnet Hà Nội, SG `thi-web`, EBS 50 GB, tắt auto-assign public IP.
8. **Elastic IP:** cấp phát từ network border group `ap-southeast-1-han-1` (EIP của Region Singapore không gắn được vào máy ở Local Zone), gắn vào instance. Từ đây suy ra `API_DOMAIN`.
9. **Snapshot:** Data Lifecycle Manager snapshot EBS hằng ngày, giữ 7 bản.

## 5. Cài đặt server (SSH vào EC2)

1. `apt update && apt upgrade`, bật `unattended-upgrades`.
2. Cài Docker Engine + Compose plugin theo hướng dẫn chính thức của Docker cho Ubuntu.
3. Tạo `/srv/thi/data`, clone repo vào `/srv/thi/app` (deploy key chỉ đọc nếu repo private).
4. Tạo `/srv/thi/app/.env` từ `.env.example`, điền secret thật, `API_DOMAIN`, `FRONTEND_ORIGIN`. Không commit.
5. Chạy `deploy/deploy.sh`; kiểm tra `https://<API_DOMAIN>/api/health`.

## 6. Frontend trên Vercel (làm tay một lần)

1. Vercel → New Project → import repo GitHub, **Root Directory = `frontend`**, framework Vite (build `npm run build`, output `dist`).
2. Environment Variable `VITE_API_BASE=https://<API_DOMAIN>` (Production). Đổi biến này thì phải redeploy.
3. `frontend/vercel.json` rewrite mọi đường dẫn về `index.html` (SPA, cần cho `/phone/:id`).
4. Đặt tên project để có `https://<tên>.vercel.app`, điền vào `FRONTEND_ORIGIN` trong `.env` server rồi chạy lại `deploy.sh`.

## 7. File cần có trong repo

| File | Nội dung |
|---|---|
| `Dockerfile` | Đã có (multi-stage). Production: `CMD python run.py` (không seed); dist vẫn build để dùng cho chế độ LAN |
| `docker-compose.yml` | Chế độ Demo LAN (HTTPS tự ký, seed tài khoản demo) — giữ nguyên |
| `docker-compose.prod.yml` | backend + caddy, mẫu bên dưới |
| `deploy/Caddyfile` | dùng `{$API_DOMAIN}` |
| `deploy/deploy.sh` | `git pull` → `docker compose -f docker-compose.prod.yml up -d --build` → chờ healthcheck, lỗi thì in log backend |
| `.env.example` | Mọi biến cần thiết, không có giá trị thật |
| `frontend/vercel.json` | rewrite SPA |
| `GET /api/health` | Đã có; trả thêm `"status":"ok"` |

Mẫu `docker-compose.prod.yml`:

```yaml
services:
  backend:
    build: .
    env_file: .env
    environment:
      APP_ENV: production
      PROCTOR_DATA_DIR: /data
    volumes:
      - /srv/thi/data:/data
    expose: ["8000"]
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')"]
      interval: 30s
      timeout: 5s
      retries: 3

  caddy:
    image: caddy:2
    ports: ["80:80", "443:443"]
    environment:
      API_DOMAIN: ${API_DOMAIN:?Dat API_DOMAIN trong .env}
    volumes:
      - ./deploy/Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy_data:/data
      - caddy_config:/config
    depends_on: [backend]
    restart: unless-stopped

volumes:
  caddy_data:
  caddy_config:
```

Mẫu `deploy/Caddyfile`:

```
{$API_DOMAIN} {
    encode gzip
    reverse_proxy backend:8000
}
```

Caddy tự xử lý nâng cấp WebSocket. Volume `caddy_data` giữ chứng chỉ; đừng xoá, nếu không Caddy sẽ xin lại và có thể chạm giới hạn của Let's Encrypt.

## 8. Đo tải (trước khi cho thí sinh thật vào)

1. Từ máy khác, chạy song song N tiến trình `simulate_client.py` (N = 1, 5, 10, 20...) trỏ vào `https://<API_DOMAIN>`.
2. Ghi lại: % CPU, RAM (`docker stats`), độ trễ khung hình → cảnh báo, số khung bị bỏ, băng thông vào.
3. Chốt: số thí sinh tối đa mỗi ca, loại instance, tốc độ khung hình và độ phân giải client gửi lên.
4. Đưa kết quả vào chương đánh giá của báo cáo (bảng chịu tải + chi phí ước tính mỗi ca thi).

## 9. Chi phí và vận hành

- Lưu lượng vào AWS (video thí sinh đẩy lên) miễn phí; lưu lượng ra (giám thị xem video, tải bằng chứng) tính phí. Giá ở Local Zone cao hơn Region.
- **Stop** instance khi không có ca thi/không demo. Khi stop, EBS và Elastic IP vẫn tính phí (nhỏ). Không **terminate** nếu chưa có snapshot. Elastic IP giữ nguyên nên `API_DOMAIN` không đổi.
- Đổi loại instance: stop → Change instance type → start.
- Xem Cost Explorer mỗi tuần.

## 10. Safe Exam Browser (SEB)

- Trang thi trên máy tính **chỉ** chạy trong SEB (Windows/macOS). Trang camera điện thoại mở bằng trình duyệt thường (SEB không có bản Android), được khoá bằng `phone_token` trong QR.
- Mỗi ca thi có file cấu hình `.seb` do server sinh (giám thị tải về, gửi cho thí sinh). Server lưu Config Key của ca thi và kiểm tra header `X-SafeExamBrowser-ConfigKeyHash` = SHA-256(URL request + Config Key) ở mọi API thuộc lượt thi và khi cấp vé WebSocket camera chính.
- Vì hash phụ thuộc URL đầy đủ, backend phải dựng lại URL công khai từ `X-Forwarded-Proto/Host` của Caddy.
- `.seb` phải cho phép camera, cho phép cả `FRONTEND_ORIGIN` và `https://<API_DOMAIN>` trong bộ lọc URL.
- Dev: `PROCTOR_SEB_ENFORCE=false` để thử bằng trình duyệt thường. Production mặc định bật.

## 11. Bảo mật

- Port 22 chỉ mở cho IP cá nhân; SSH bằng key, tắt đăng nhập mật khẩu.
- Không commit access key AWS, `.pem`, `.env`. Agent không chạy lệnh `aws`/SSH tạo/xoá/sửa tài nguyên khi người dùng chưa đồng ý.
- Mật khẩu giám thị mạnh; giới hạn số lần đăng nhập sai; production không tạo tài khoản demo, `app.seed` từ chối chạy.

## 12. Dữ liệu cá nhân

Căn cứ: Luật Bảo vệ dữ liệu cá nhân số 91/2025/QH15 (hiệu lực 01/01/2026), Nghị định 356/2025/NĐ-CP. Đây là mức tối thiểu cho đồ án, không phải tư vấn pháp lý.
- Màn hình đồng ý trước khi thi: thu hình từ camera nào, để làm gì, lưu bao lâu, ai được xem. Không đánh dấu sẵn; server ghi thời điểm đồng ý và từ chối bắt đầu thi nếu chưa đồng ý.
- Chỉ giám thị xem được bằng chứng.
- Tự xoá bằng chứng (ảnh, clip, khung thô) sau **30 ngày** (`PROCTOR_EVIDENCE_RETENTION_DAYS`).
- Dữ liệu và snapshot chỉ nằm ở Local Zone Hà Nội; không sao lưu sang Region khác.

## 13. Checklist trước buổi bảo vệ / ca thi thật

- [ ] Instance đang chạy, `deploy.sh` xong, healthcheck OK.
- [ ] Mở `https://<tên>.vercel.app` trên điện thoại không có cảnh báo chứng chỉ.
- [ ] Đăng nhập giám thị, tạo ca thi, thêm thí sinh, tải file `.seb`.
- [ ] Thử 1 thí sinh thật: mở `.seb` bằng SEB, webcam + điện thoại quét QR, cảnh báo hiện trên `/proctor`.
- [ ] Có snapshot EBS mới nhất.
- [ ] Dự phòng: laptop chạy chế độ Demo LAN + video ghi sẵn + `simulate_client.py`.
