# Hướng dẫn đưa hệ thống lên Internet (AWS + Vercel)

Làm lần lượt từ bước 1 đến bước 7. Lần đầu mất khoảng một buổi, phần lớn là chờ AWS duyệt tài khoản và chờ build.
Chỉ cần demo nhanh, chưa muốn dùng AWS: xem [mục 11](#11-demo-nhanh-không-cần-aws-cloudflare-tunnel).

## Tổng quan

```
Máy thí sinh (SEB) ──┐ tải trang web  ┌─► Vercel:  https://TEN.vercel.app        (giao diện, miễn phí)
Điện thoại (quét QR) ┤────────────────┘
Trình duyệt giám thị ┘ API + video ─────► AWS EC2 tại Hà Nội: https://IP.sslip.io
                                            Caddy (HTTPS tự động) → backend (nhận diện, cảnh báo, dữ liệu)
```

**Vì sao cần hai nơi?** Vercel chỉ chạy được trang tĩnh. Phần nhận diện hình ảnh phải chạy liên tục và giữ kết nối
WebSocket suốt giờ thi, nên cần một máy chủ thật.

Trong hướng dẫn, thay các giá trị sau bằng của bạn:

| Ký hiệu | Ví dụ | Có từ bước |
|---|---|---|
| `IP` | `13.250.1.2` | 2.6 |
| `API_DOMAIN` | `13-250-1-2.sslip.io` (đổi dấu chấm thành gạch nối) | 2.6 |
| `TEN.vercel.app` | `thi-hust.vercel.app` | 3 |

### Chi phí

Giá niêm yết tại Hà Nội, lấy từ bảng giá AWS ngày 24/12/2026, chưa gồm thuế:

| Khoản | Giá | Bật 24/7 cả tháng | Chỉ bật 20 giờ/tháng |
|---|---|---|---|
| Máy `c7i.xlarge` (4 vCPU, 8 GB) | 0,2058 USD/giờ | khoảng 150 USD | khoảng 4 USD |
| Ổ đĩa gp3 50 GB | 0,1344 USD/GB/tháng | 6,7 USD | 6,7 USD (tính cả khi tắt máy) |
| Địa chỉ IP tĩnh | khoảng 0,005 USD/giờ | khoảng 3,7 USD | khoảng 3,7 USD (tính cả khi tắt máy) |
| Vercel gói Hobby | 0 | 0 | 0 |

**Tắt máy (Stop) mỗi khi dùng xong** là cách tiết kiệm lớn nhất. Tài khoản AWS mới được tặng tới 200 USD credit.

---

## 1. Đưa mã nguồn lên GitHub

Cả Vercel và máy chủ đều lấy mã từ GitHub. Trên máy bạn:

```powershell
cd d:\CODE\multicam-proctoring
git status                 # xem những gì sắp đưa lên; KHÔNG được có .env hay file .pem
git add -A
git commit -m "Chuan bi deploy"
git push
```

Nhánh đang dùng là `report/home-exam-update`, cũng là nhánh mặc định trên GitHub. Nếu bạn đổi sang nhánh khác (ví dụ `main`),
nhớ đổi cả ở bước 3 và bước 4.3.

---

## 2. Tạo máy chủ trên AWS

### 2.1. Tài khoản

1. Đăng ký tại <https://aws.amazon.com> (cần thẻ Visa/Mastercard).
2. Khi được hỏi gói, chọn **Paid plan**. Gói Free chỉ cho dùng một số loại máy nhỏ, không có `c7i.xlarge`. Paid plan vẫn được nhận credit.
3. Bật xác thực hai lớp (MFA) cho tài khoản.
4. **Billing → Budgets → Create budget**: đặt cảnh báo email ở mức 10 USD và 30 USD.

### 2.2. Chọn vùng và bật Local Zone Hà Nội

1. Góc trên bên phải, chọn vùng **Asia Pacific (Singapore) `ap-southeast-1`**.
2. Vào **EC2 → Settings → Zones** (hoặc **AWS Global View → Regions and Zones → Local Zones**).
3. Tìm **Hanoi `ap-southeast-1-han-1`** → **Opt in / Enable**. Chờ vài phút.

> **Không bật được Hà Nội?** Dùng thẳng vùng Singapore: bỏ qua 2.2 và 2.3, chọn subnet mặc định ở bước 2.5. Giá máy bằng nhau.
> Khi đó dữ liệu khuôn mặt nằm ở nước ngoài, trái với câu "máy chủ đặt tại Việt Nam" trên màn hình đồng ý. Phải sửa câu đó
> trong `frontend/src/pages/candidate/Consent.tsx` trước khi cho người khác dùng.

### 2.3. Tạo subnet ở Hà Nội

1. **VPC → Subnets → Create subnet**, chọn VPC mặc định (`default`).
2. Availability Zone: **`ap-southeast-1-han-1a`**.
3. IPv4 subnet CIDR: `172.31.100.0/24` (báo trùng thì đổi số 100 thành số khác).
4. Tạo xong, mở tab **Route table** của subnet, kiểm tra có dòng `0.0.0.0/0 → igw-...`.

### 2.4. Kiểm tra hạn mức

**Service Quotas → Amazon EC2 → Running On-Demand Standard (A, C, D, H, I, M, R, T, Z) instances.**
Cần ít nhất **4** vCPU. Nếu thấp hơn, bấm **Request increase**; có thể phải chờ vài giờ đến một ngày,
nên làm sớm.

### 2.5. Tạo máy

**EC2 → Instances → Launch instances**:

| Mục | Chọn |
|---|---|
| Name | `thi-backend` |
| AMI | Ubuntu Server 24.04 LTS, 64-bit (x86) |
| Instance type | `c7i.xlarge`, đủ cho khoảng 4 thí sinh cùng lúc (xem [mục 9](#9-chọn-cỡ-máy)) |
| Key pair | **Create new key pair** → `thi-key`, RSA, `.pem`. Lưu file vào `C:\Users\<bạn>\.ssh\thi-key.pem`, **không để trong repo** |
| Network → Subnet | subnet Hà Nội vừa tạo |
| Auto-assign public IP | **Disable** |
| Security group | Tạo mới tên `thi-web` với 3 luật bên dưới |
| Storage | 50 GB, gp3 |

Luật vào (inbound) của security group:

| Loại | Cổng | Nguồn |
|---|---|---|
| SSH | 22 | **My IP** |
| HTTP | 80 | Anywhere `0.0.0.0/0` |
| HTTPS | 443 | Anywhere `0.0.0.0/0` |

Cổng 80 phải mở thì mới xin được chứng chỉ HTTPS.

### 2.6. Gắn địa chỉ IP tĩnh

1. **EC2 → Elastic IPs → Allocate Elastic IP address**.
2. **Network border group: `ap-southeast-1-han-1`**. Chọn nhầm `ap-southeast-1` thì IP không gắn được vào máy ở Hà Nội.
3. Chọn IP vừa tạo → **Actions → Associate** → máy `thi-backend`.

Ghi lại `IP` và suy ra `API_DOMAIN`: `13.250.1.2` → `13-250-1-2.sslip.io`. Không cần đăng ký tên miền này:
sslip.io là dịch vụ miễn phí tự trỏ tên miền về đúng IP nằm trong tên.

Kiểm tra trên máy bạn: `nslookup 13-250-1-2.sslip.io` phải trả về đúng IP.

---

## 3. Đưa giao diện lên Vercel

1. Đăng nhập <https://vercel.com> bằng GitHub → **Add New → Project** → chọn repo `multicam-proctoring`.
2. **Project Name**: đặt tên ngắn, ví dụ `thi-hust`.
3. **Root Directory**: bấm **Edit**, chọn **`frontend`**. Quên bước này là build lỗi.
4. Framework Preset: **Vite**. Lệnh build đã có sẵn trong `frontend/vercel.json`.
5. **Environment Variables**, thêm:

   | Name | Value |
   |---|---|
   | `VITE_API_BASE` | `https://API_DOMAIN`, ví dụ `https://13-250-1-2.sslip.io` (không có `/` ở cuối) |

6. Bấm **Deploy**, chờ khoảng 1 phút.
7. Trong **Settings → Domains**, ghi lại tên miền chính, ví dụ `thi-hust.vercel.app`. Nếu tên đã có người dùng, Vercel tự thêm hậu tố,
   nên hãy chép đúng tên hiển thị ở đây.
8. Trong **Settings → Git** (hoặc **Environments → Production**), kiểm tra nhánh Production đúng là nhánh bạn vừa push.

Lúc này mở trang đã thấy màn hình đăng nhập, nhưng **chưa đăng nhập được** vì máy chủ chưa chạy.

> Luôn dùng tên miền chính. Các link dài kiểu `thi-hust-abc123.vercel.app` là bản xem thử, máy chủ sẽ từ chối vì không nằm trong danh sách cho phép.

---

## 4. Cài đặt máy chủ

### 4.1. Kết nối SSH

Trên PowerShell. Hai lệnh `icacls` chỉ cần chạy một lần, để SSH chấp nhận file khoá:

```powershell
icacls "$HOME\.ssh\thi-key.pem" /inheritance:r
icacls "$HOME\.ssh\thi-key.pem" /grant:r "$($env:USERNAME):R"
ssh -i "$HOME\.ssh\thi-key.pem" ubuntu@IP
```

Các lệnh từ đây tới hết mục 4 chạy **trên máy chủ**.

### 4.2. Cài Docker

```bash
sudo apt-get update && sudo apt-get -y upgrade
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker ubuntu
exit
```

Kết nối SSH lại để quyền mới có hiệu lực, rồi kiểm tra: `docker compose version`.

### 4.3. Tải mã nguồn

Repo **private** thì tạo khoá chỉ đọc cho máy chủ (repo public thì bỏ qua, dùng link `https://` để clone):

```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519
cat ~/.ssh/id_ed25519.pub
```

Chép dòng in ra vào GitHub: repo → **Settings → Deploy keys → Add deploy key**, **không** tích "Allow write access". Sau đó:

```bash
sudo mkdir -p /srv/thi && sudo chown ubuntu:ubuntu /srv/thi
git clone -b report/home-exam-update git@github.com:hunganh1310/multicam-proctoring.git /srv/thi/app
cd /srv/thi/app
```

### 4.4. Tạo file cấu hình `.env`

Sửa **ba dòng đầu** cho đúng rồi dán cả khối. Khoá bí mật được sinh tự động:

```bash
API_DOMAIN=13-250-1-2.sslip.io
WEB=https://thi-hust.vercel.app
MATKHAU='DatMatKhauManh-2026'

cat > .env <<EOF
API_DOMAIN=$API_DOMAIN
PROCTOR_SECRET_KEY=$(openssl rand -hex 32)
PROCTOR_ADMIN_USER=giamthi
PROCTOR_ADMIN_PASSWORD=$MATKHAU
PROCTOR_CORS_ORIGINS=$WEB
PROCTOR_PUBLIC_BASE_URL=$WEB
PROCTOR_API_PUBLIC_URL=https://$API_DOMAIN
PROCTOR_SEB_ENFORCE=false
PROCTOR_EVIDENCE_RETENTION_DAYS=30
EOF
chmod 600 .env
```

- Mật khẩu **không dùng ký tự `$`**, vì Docker Compose hiểu nhầm thành biến.
- Mật khẩu này chỉ có tác dụng ở **lần chạy đầu tiên**. Muốn đổi về sau, xem [mục 8](#đổi-mật-khẩu-giám-thị).
- `PROCTOR_SEB_ENFORCE=false` để thử bằng trình duyệt thường trước. Thi thật thì bật lại ở bước 7.
- Thí sinh tự đăng ký được tài khoản. Muốn tắt, thêm dòng `PROCTOR_ALLOW_REGISTER=false`.

### 4.5. Chạy

```bash
bash deploy/deploy.sh
```

Lần đầu mất khoảng 5–15 phút (tải thư viện và mô hình nhận diện). Thành công khi thấy:

```
[deploy] backend healthy
[deploy] OK: https://13-250-1-2.sslip.io/api/health
[deploy] xong
```

Nếu chỉ có cảnh báo "chưa truy cập được https://...", chờ 1 phút cho Caddy xin chứng chỉ rồi mở lại link đó. Vẫn lỗi thì xem [mục 10](#10-xử-lý-sự-cố).

---

## 5. Kiểm tra hai phần đã nối với nhau

1. Mở `https://API_DOMAIN/api/health` → phải có `"models_ready":true`. Nếu là `false`, chờ thêm 30 giây.
2. Mở `https://TEN.vercel.app`, đăng nhập `giamthi` với mật khẩu vừa đặt → vào được trang **Ca thi**.

---

## 6. Chạy thử một ca thi và kiểm tra cảnh báo

**Giám thị (máy tính 1):**
1. Tạo ca thi. Phần Câu hỏi: bấm **Nhập từ file JSON/CSV**, chọn `demo/de_thi_mau.json`, rồi **Lưu câu hỏi**.
2. Phần Thí sinh: **+ Thêm thí sinh**, đánh dấu chọn, rồi **Lưu danh sách**. Quên bấm lưu thì thí sinh không thấy ca thi.
3. Bấm **Mở màn hình giám sát** và để nguyên.

**Thí sinh (máy tính 2, hoặc cửa sổ ẩn danh):**
1. Mở `https://TEN.vercel.app`, đăng nhập → **Vào phòng thi** → đồng ý → chụp khuôn mặt → hiệu chỉnh micro (3 giây im lặng).
2. Điện thoại quét mã QR. Đặt điện thoại bên cạnh, **thấy rõ đầu, thân và hai tay**.
3. **Bắt đầu làm bài.** Ngồi thẳng, nhìn màn hình khoảng 3 giây đầu để hệ thống lấy tư thế chuẩn.

**Thử từng cảnh báo** và nhìn màn hình giám sát:

| Làm thử | Cảnh báo | Kêu sau khoảng |
|---|---|---|
| Giơ điện thoại lên | Điện thoại | 1–2 giây |
| Người thứ hai vào khung hình | Người thứ hai | 2–3 giây |
| Rời khỏi ghế | Vắng mặt | 3–5 giây |
| Quay mặt sang bên | Quay đầu/liếc mắt ra ngoài lâu | 4 giây; 9 giây nếu camera phụ thấy tay |
| Cúi nhìn xuống đùi | Nhìn xuống dưới bàn/đùi lâu | 5 giây; 12 giây nếu camera phụ thấy đủ hai tay |
| Bật nhạc thật to | Tiếng ồn lớn, bài thi tự tạm dừng | 1,5 giây |
| Người khác nói trong khi bạn ngậm miệng | Có giọng nói nhưng thí sinh không mấp máy miệng | 2 giây |
| Chuyển sang tab khác | Rời tab | ngay |
| Tắt trang camera trên điện thoại | Mất camera | ngay; sau 5 giây bài thi tự tạm dừng |

Bấm vào cảnh báo để xem ảnh, đoạn video và âm thanh bằng chứng, rồi **Xác nhận gian lận** hoặc **Bác bỏ**. Nộp bài xong, điểm hiện ở cả hai phía.

**Thử tạm dừng và tiếp tục:**
- Giám thị bấm **Tạm dừng bài thi** (trong khung bằng chứng, hoặc trên ô của thí sinh ở màn hình giám sát). Thí sinh thấy thông báo, đề bị ẩn, đồng hồ dừng. Bấm **Tiếp tục bài thi** để thi tiếp.
- Mất webcam, camera phụ (nếu ca thi bắt buộc) hoặc micro quá 5 giây thì bài thi tự tạm dừng. Thiết bị nối lại vẫn phải chờ giám thị bấm **Tiếp tục bài thi**, nên cần có giám thị trực suốt ca thi.
- **Kết thúc bài thi** chỉ hiện khi bài đang tạm dừng, và **không hoàn tác được**. Điểm được chấm từ các câu đã lưu.

---

## 7. Bật Safe Exam Browser cho thi thật

1. Trên máy chủ:
   ```bash
   cd /srv/thi/app
   sed -i 's/^PROCTOR_SEB_ENFORCE=.*/PROCTOR_SEB_ENFORCE=true/' .env
   docker compose -f docker-compose.prod.yml up -d
   ```
2. Giám thị mở ca thi → **Tải file .seb** → gửi file cho thí sinh.
3. Thí sinh cài Safe Exam Browser từ <https://safeexambrowser.org/download_en.html>, rồi **nhấp đúp vào file `.seb`**.
4. Mở bằng trình duyệt thường phải hiện "Cần mở bài thi bằng Safe Exam Browser".

Tải lại file `.seb` và gửi lại cho thí sinh mỗi khi đổi tên miền hoặc đổi mật khẩu thoát SEB.
Điện thoại vẫn quét QR bằng trình duyệt thường, không cần SEB.

> Phần SEB mới được kiểm thử bằng cách giả lập header, **chưa chạy với SEB thật**. Hãy thử trước ngày thi ít nhất vài hôm.
> Nếu SEB không mở được camera, tạm đặt lại `PROCTOR_SEB_ENFORCE=false`.

---

## 8. Vận hành hằng ngày

Lệnh trên máy chủ chạy trong `/srv/thi/app`.

| Việc | Cách làm |
|---|---|
| Tắt máy khi dùng xong | AWS Console → EC2 → Instance state → **Stop**. **Không chọn Terminate**: máy và ổ đĩa có thể bị xoá |
| Bật lại | **Start**, chờ 1–2 phút. Hệ thống tự chạy, địa chỉ giữ nguyên |
| Cập nhật máy chủ sau khi sửa code | `git push` ở máy bạn, rồi chạy `bash deploy/deploy.sh` trên máy chủ. Tránh làm giữa giờ thi |
| Cập nhật giao diện | Chỉ cần `git push`, Vercel tự build |
| Đổi `VITE_API_BASE` | Sửa trên Vercel, rồi **Deployments → ⋯ → Redeploy** |
| Xem log | `docker compose -f docker-compose.prod.yml logs -f --tail 100 backend` |
| Trạng thái, CPU, RAM | `docker compose -f docker-compose.prod.yml ps` và `docker stats` |
| Sao lưu CSDL | `sudo bash deploy/backup.sh` → file nằm ở `/srv/thi/backups`, giữ 7 bản |
| Tự sao lưu mỗi đêm | `sudo crontab -e`, thêm `30 2 * * * bash /srv/thi/app/deploy/backup.sh` |

Dữ liệu (tài khoản, bài thi, bằng chứng) nằm ở `/srv/thi/data`, không mất khi cập nhật hay khởi động lại. Bằng chứng tự xoá sau 30 ngày.

Mạng nhà bạn đổi IP thì SSH sẽ bị treo: vào security group `thi-web`, sửa luật SSH, chọn lại **My IP**.

### Đổi mật khẩu giám thị

```bash
docker compose -f docker-compose.prod.yml exec backend python -c "
from getpass import getpass
from app.db import SessionLocal
from app.models import User
from app.auth import hash_password
with SessionLocal() as db:
    u = db.query(User).filter_by(username='giamthi').one()
    u.password_hash = hash_password(getpass('Mat khau moi: '))
    db.commit()
print('Da doi mat khau')"
```

---

## 9. Chọn cỡ máy

Hệ thống nhắm tới 5 lần nhận diện mỗi giây cho mỗi thí sinh (2 camera). Số lần thực đạt khi thi cùng lúc:

| Thí sinh cùng lúc | 4 CPU (như `c7i.xlarge`) | 8 CPU (như `c7i.2xlarge`) |
|---|---|---|
| 1 | 5,0 | chưa đo |
| 2 | 5,0 | 4,8 |
| 3 | 4,6 | 4,7 |
| 4 | 4,3 | 4,5 |
| 5 | 3,6 | chưa đo |
| 6 | chưa đo | 3,3 |
| 8 | chưa đo | 2,5 |

Đo bằng video giả lập trên laptop Ryzen 7 5800H, giới hạn số CPU của container. Máy AWS thật có thể khác, nên hãy thử trước
với đúng số người sẽ thi.

- **Tới 4 thí sinh cùng lúc: `c7i.xlarge` là đủ.** RAM chỉ dùng khoảng 1,2 GB.
- **`c7i.2xlarge` đắt gấp đôi nhưng gần như không thêm được thí sinh**, vì các lượt thi phải xếp hàng dùng chung mô hình nhận diện.
- Nhiều hơn 4 người: chia thành nhiều ca, hoặc dựng thêm một máy chủ và một trang Vercel riêng cho nhóm thứ hai.
- Quá tải thì hệ thống không dừng, chỉ nhận diện thưa hơn, nên dễ bỏ sót hành vi diễn ra nhanh.

Đổi cỡ: **Stop** → **Actions → Instance settings → Change instance type** → **Start**. IP và dữ liệu giữ nguyên.

---

## 10. Xử lý sự cố

| Hiện tượng | Nguyên nhân và cách sửa |
|---|---|
| Đăng nhập báo "Không kết nối được máy chủ" | Mở `https://API_DOMAIN/api/health`. Nếu không mở được: máy đang tắt hoặc lỗi HTTPS (dòng dưới). Nếu mở được: `VITE_API_BASE` sai (sửa rồi Redeploy), hoặc `PROCTOR_CORS_ORIGINS` không khớp **chính xác** địa chỉ trang (có `https://`, không có `/` cuối) |
| `https://API_DOMAIN` báo lỗi chứng chỉ hoặc không mở được | Kiểm tra security group đã mở cổng 80 và 443, `nslookup` ra đúng IP, rồi xem `docker compose -f docker-compose.prod.yml logs caddy` |
| `deploy.sh` báo "biến chưa đặt hoặc còn giá trị mẫu" | Mở `.env` điền nốt các biến được liệt kê |
| Sửa `.env` nhưng không thấy tác dụng | Chạy `docker compose -f docker-compose.prod.yml up -d`. Lệnh `restart` **không** đọc lại `.env` |
| `models_ready` luôn `false` | `docker compose -f docker-compose.prod.yml logs backend`, tìm dòng "Không nạp được mô hình CV" |
| Mã QR mở ra trang lạ hoặc không vào được | `PROCTOR_PUBLIC_BASE_URL` phải là địa chỉ Vercel; sửa rồi chạy `up -d` |
| Thí sinh không thấy ca thi | Giám thị chưa bấm **Lưu danh sách** |
| Trình duyệt không hỏi quyền camera | Trang phải mở bằng `https://`. Bấm biểu tượng ổ khoá trên thanh địa chỉ để cấp lại quyền camera, micro |
| iPhone tắt màn hình là mất camera | Cài đặt → Màn hình → Tự động khoá → **Không bao giờ**, và cắm sạc |
| Bài thi bị tạm dừng liên tục vì mất camera hoặc micro | Mạng nhà thí sinh yếu. Tăng thời gian chờ trong `.env`, ví dụ `PROCTOR_DEVICE_LOST_PAUSE_S=10`, rồi chạy `docker compose -f docker-compose.prod.yml up -d` |
| Cảnh báo tới chậm dần | Quá nhiều thí sinh cùng lúc, chia nhỏ ca thi (mục 9) |
| Wi-Fi không phân giải được `sslip.io` | Đổi DNS sang `8.8.8.8`, hoặc dùng tên miền riêng: trỏ bản ghi A về `IP`, đổi `API_DOMAIN` và `PROCTOR_API_PUBLIC_URL` trong `.env`, đổi `VITE_API_BASE` trên Vercel |
| Launch instance báo vượt vCPU limit | Xin tăng hạn mức (mục 2.4) |

---

## 11. Demo nhanh, không cần AWS (Cloudflare Tunnel)

Máy tính của bạn làm máy chủ, Cloudflare cho một địa chỉ HTTPS tạm. Miễn phí, hợp để demo hoặc dự phòng khi bảo vệ.
Máy phải bật suốt, và **địa chỉ đổi sau mỗi lần chạy**.

Cửa sổ PowerShell 1, để nguyên sau khi chạy:

```powershell
& "$HOME\.local\bin\cloudflared.exe" tunnel --no-autoupdate --url https://localhost:8443 --no-tls-verify
```

Chép địa chỉ `https://....trycloudflare.com` vừa hiện ra. Cửa sổ PowerShell 2:

```powershell
cd d:\CODE\multicam-proctoring\frontend; npm run build
cd ..\backend
.venv\Scripts\python -m app.seed
$env:PROCTOR_PUBLIC_BASE_URL = "https://....trycloudflare.com"
.venv\Scripts\python run.py
```

Mở địa chỉ `trycloudflare.com` trên mọi thiết bị, không mở `localhost`. Tài khoản mẫu: `giamthi` / `giamthi123` và
`sv01`…`sv03` / `123456`. Đây là mật khẩu ai cũng đoán được, nên tắt tunnel ngay khi demo xong.

---

## 12. Dùng nhà cung cấp khác

- **VPS bất kỳ** (Ubuntu 24.04, từ 4 vCPU, 8 GB RAM, có IP tĩnh, mở cổng 80 và 443): bỏ qua bước 2, làm từ bước 3 như bình thường.
- **Netlify hoặc Cloudflare Pages thay Vercel:** thư mục gốc `frontend`, lệnh build `npm run build`, thư mục xuất `dist`, biến `VITE_API_BASE`,
  và cấu hình chuyển mọi đường dẫn về `index.html`.
- **Không chạy được toàn bộ trên Vercel, Netlify hay gói miễn phí của Render:** các nơi này không đủ CPU, hoặc không giữ được WebSocket và dữ liệu.

## 13. Trước buổi bảo vệ

- [ ] Hôm trước: Start máy, chạy lại toàn bộ [mục 6](#6-chạy-thử-một-ca-thi-và-kiểm-tra-cảnh-báo) bằng đúng điện thoại và laptop sẽ dùng.
- [ ] `sudo bash deploy/backup.sh`.
- [ ] Thử cả phương án dự phòng ở mục 11.
- [ ] Sạc điện thoại, tắt tự động khoá màn hình.
- [ ] Xong việc: **Stop** máy AWS.
