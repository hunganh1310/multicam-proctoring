# CLAUDE.md

Đồ án tốt nghiệp (SOICT – HUST, kỳ 20261): **Hệ thống thi trực tuyến giám sát thí sinh bằng nhiều camera (webcam + điện thoại), dùng thị giác máy tính phát hiện gian lận**. Repo gồm 3 phần: `backend/` (FastAPI + CV), `frontend/` (React), `report/` (quyển đồ án LaTeX).

Người dùng giao tiếp bằng tiếng Việt: trả lời bằng tiếng Việt. Giao diện, log, docstring viết tiếng Việt; tên biến/hàm/file viết tiếng Anh.

## Bản đồ ngữ cảnh (đọc khi cần, không đọc hết mỗi phiên)

| File | Khi nào đọc |
|---|---|
| `.claude/context/architecture.md` | Sửa luồng dữ liệu, thêm module, không biết sửa ở đâu |
| `.claude/context/protocol.md` | Đụng gói khung hình nhị phân, WebSocket, đồng bộ đồng hồ |
| `.claude/context/roadmap.md` | Bắt đầu một việc mới, hỏi "còn gì chưa xong" |
| `.claude/context/deployment.md` | Docker, HTTPS, chạy demo trên LAN/server |
| `.claude/context/report-status.md` | Sửa báo cáo, các `\TODO`, quy ước LaTeX |

Bối cảnh sản phẩm: thí sinh **thi tại nhà** (mô hình tổ chức thi chứng chỉ như AWS, CCNA...). Trang thi trên máy tính chỉ chạy trong **Safe Exam Browser (SEB)**; điện thoại là camera phụ mở bằng trình duyệt thường qua QR. **Ưu tiên đồng bộ 2 luồng camera** trên đường truyền Internet gia đình (băng thông hạn chế).

## Lệnh thường dùng

Python 3.11 trong `backend/.venv` (tạo bằng `uv`). Trên Windows dùng `.venv/Scripts/python`, trên Linux/Docker/phiên cloud dùng `.venv/bin/python`. Các lệnh dưới đây chạy từ `backend/`:

```bash
.venv/Scripts/python -m pytest -q                 # toàn bộ test, vài giây
.venv/Scripts/python run.py                       # HTTPS :8443, tự sinh cert (cần cho điện thoại)
.venv/Scripts/python run.py --http 8000           # HTTP chỉ localhost (trình duyệt tích hợp từ chối cert tự ký)
.venv/Scripts/python -m app.seed                  # tạo giám thị + thí sinh + ca thi mẫu
.venv/Scripts/python -X utf8 scripts/simulate_client.py --user sv01 --main a.mp4 --side b.mp4   # thí sinh giả lập
.venv/Scripts/python -m eval.run_offline <thư mục kịch bản...> [--reuse]
.venv/Scripts/python -m eval.evaluate eval/results --latex ../report/Bang
uv pip install --python .venv -r requirements-dev.txt  # uv ở ~/.local/bin/uv
```

Frontend (`frontend/`): `npm run build` (tsc + vite → `frontend/dist`, backend phục vụ trực tiếp) hoặc `npm run dev` (HTTPS :5173, proxy `/api` `/ws` → `https://localhost:8443`).

Tài khoản demo (chỉ dùng cho dev/demo, không dùng khi triển khai công khai): `giamthi/giamthi123` (giám thị), `sv01..sv03/123456` (thí sinh).

## Quy ước & bẫy đã gặp

**Môi trường**
- Console Windows cp1258: `app/__init__.py` đã reconfigure UTF-8; script chạy ngoài package dùng `python -X utf8`.
- Không dùng heredoc của Bash để ghi nội dung có `\` (LaTeX, regex) vì nó làm hỏng dấu gạch chéo ngược. Dùng Write/Edit.
- OpenCV: chỉ dùng `opencv-contrib-python` (cần cho SFace/YuNet); numpy `<2` vì mediapipe.

**Pipeline & dữ liệu**
- Thời gian: mọi `ts` trong pipeline là **giây theo đồng hồ server** (float); trên dây là **ms** (double). Client tự hiệu chỉnh offset.
- Bằng chứng mỗi camera là 3 giá trị `True/False/None`. `None` nghĩa là "không biết", **không** phải "không có". Đừng gộp `None` thành `False`.
- Lịch chạy module CV dựa trên `last_run` từng module (xem `test_schedule.py`); đổi lịch thì chạy lại test này.

**Thay đổi có hiệu ứng dây chuyền** (sửa A thì phải sửa cả B)
| Sửa | Phải cập nhật kèm |
|---|---|
| Ngưỡng/luật trong `app/risk/rules.py` | `test_risk_engine.py` + bảng luật Chương 5 + chạy lại eval nếu số liệu trong báo cáo bị ảnh hưởng |
| Thêm loại sự kiện | `EVENT_LABELS` trong `frontend/src/lib/api.ts` (skill `add-detection-rule`) |
| Định dạng gói tin / thông điệp WS | Backend + frontend + `simulate_client.py` + `protocol.md`, làm tuần tự, không chia song song |
| Kết quả eval | Bảng trong `report/Bang` (sinh bằng `eval.evaluate --latex`, không sửa tay) |

**LaTeX**
- TikZ `\foreach`: không đặt biến trùng lệnh LaTeX (`\u`, `\l`, `\c`...); nhãn có `/` phải bọc `{}`.

**Git & dữ liệu cá nhân**
- `backend/data`, `backend/models`, `backend/certs`, `.env`, `report_overleaf.zip` bị gitignore, không commit.
- Chỉ commit/push khi người dùng yêu cầu. Mỗi việc một nhánh `feat/...`, `fix/...`, `report/...`.
- Không đưa thông tin cá nhân (email, MSSV, ảnh/video khuôn mặt thật) vào dịch vụ ngoài hay vào repo.

## Giai đoạn hiện tại: hoàn thiện

<!-- TODO: chốt mốc thời gian, ví dụ: hạn nộp quyển, ngày bảo vệ -->
- Danh sách việc còn lại và trạng thái nằm ở `.claude/context/roadmap.md`. Làm xong việc nào thì đánh dấu ở đó, kèm cách đã kiểm chứng.
- **Đóng băng phạm vi:** không thêm tính năng mới ngoài roadmap. Nếu thấy cần, đề xuất với người dùng trước.
- Ưu tiên theo thứ tự: (1) lỗi làm hỏng demo, (2) số liệu đánh giá cho báo cáo, (3) báo cáo, (4) tinh chỉnh giao diện.

## Phân công agent

Agent chính đóng vai **điều phối**: đọc roadmap, chia việc, giao cho subagent, gộp kết quả và tự chạy kiểm chứng cuối. Định nghĩa agent nằm ở `.claude/agents/`.

| Agent | Phạm vi được sửa | Không được đụng | Kiểm chứng tối thiểu |
|---|---|---|---|
| `cv-pipeline` | `backend/app/cv/`, `backend/app/risk/`, `backend/eval/` | `frontend/`, `report/` | `pytest -q` + chạy eval liên quan |
| `backend-api` | `backend/app/` (API, WS, DB, auth) trừ `cv/` và `risk/` | `frontend/`, `report/` | `pytest -q` |
| `frontend` | `frontend/` | `backend/`, `report/` | `npm run build` |
| `report-writer` | `report/` | code | `texcheck.py report` |
| `deployer` | `Dockerfile*`, `docker-compose*.yml`, `deploy/`, `.env.example` | logic ứng dụng | `docker compose up --build` chạy được, healthcheck OK |
| `e2e-verifier` | Không sửa gì (chỉ đọc + chạy) | mọi file | Server + `simulate_client.py`, xem cảnh báo trên `/proctor` |

Quy tắc chia việc:
- Chỉ chạy **song song** khi các agent sửa các tập file không giao nhau. Việc đụng giao thức hoặc đụng cả backend lẫn frontend thì làm **tuần tự**: backend trước, frontend sau.
- Mỗi lần giao việc phải nêu: mục tiêu, file liên quan, tiêu chí xong, lệnh kiểm chứng.
- Subagent báo cáo lại theo mẫu: **Đã làm** / **File đã sửa** / **Kết quả kiểm chứng (dán output ngắn)** / **Vấn đề còn lại**. Không báo "xong" khi chưa chạy kiểm chứng.
- Thay đổi code ảnh hưởng nội dung báo cáo (luật, kiến trúc, số liệu) thì agent điều phối giao thêm việc cho `report-writer`.

## Triển khai

Thí sinh thi tại nhà nên **môi trường chính là production trên Internet**. Chi tiết từng bước ở `.claude/context/deployment.md`.

| Chế độ | Dùng khi | Cách chạy |
|---|---|---|
| Dev | Phát triển | `run.py` trên máy cá nhân |
| **Production** | Thí sinh thi thật, link công khai | Frontend tĩnh trên Vercel (`<tên>.vercel.app`, biến `VITE_API_BASE`) + backend trên AWS EC2 Local Zone Hà Nội (`ap-southeast-1-han-1a`) với `docker-compose.prod.yml` (Caddy + backend), tên miền API `<EIP>.sslip.io` |
| Demo LAN | Dự phòng khi mất mạng lúc bảo vệ | `docker compose up --build`, `HOST_LAN_IP` trong `.env` |

Kiến trúc production: trình duyệt tải trang từ Vercel; API + WebSocket video đi thẳng `Internet → Caddy :443 (Let's Encrypt, tự gia hạn) → backend :8000 (HTTP, chỉ trong mạng Docker)`. Vercel không proxy được WebSocket nên không dùng rewrite. Backend **không** tự sinh cert khi chạy production.

Nguyên tắc:
- Camera trên trình duyệt chỉ hoạt động qua HTTPS (hoặc localhost); production dùng chứng chỉ thật để điện thoại không bị cảnh báo.
- Bí mật (secret key, mật khẩu giám thị) chỉ nằm trong `.env` trên server; repo chỉ chứa `.env.example`. Production không chạy `app.seed` với tài khoản demo.
- Model CV (`backend/models`) không nằm trong git: tải bằng `scripts/download_models.py` lúc build image.
- `backend/data` (DB, bằng chứng) mount volume, sao lưu định kỳ, tự xoá bằng chứng sau 30 ngày (`PROCTOR_EVIDENCE_RETENTION_DAYS`).
- SEB: API thuộc lượt thi kiểm tra header `X-SafeExamBrowser-ConfigKeyHash`; dev tắt bằng `PROCTOR_SEB_ENFORCE=false`. Trang điện thoại không yêu cầu SEB.
- Video/ảnh khuôn mặt thí sinh là dữ liệu cá nhân: phải có màn hình đồng ý trước khi thi, chỉ giám thị xem được, dữ liệu lưu trên server tại Việt Nam.
- AWS: không commit access key, file `.pem`, `.env`. Không chạy lệnh `aws`/SSH làm thay đổi hạ tầng hay server production khi người dùng chưa đồng ý rõ ràng. Không terminate instance, không xoá snapshot/Elastic IP.
- Sửa Docker/Caddy/cấu hình server → giao `deployer`; trước buổi bảo vệ chạy checklist trong `deployment.md`.

## Kiểm chứng trước khi báo "xong"

1. `pytest -q` pass; nếu sửa frontend thì `npm run build` không lỗi TypeScript.
2. Thay đổi pipeline/luật/giao thức: chạy server + `simulate_client.py` và xem cảnh báo trên `/proctor` (skill `dev-server`, agent `e2e-verifier`).
3. Sửa báo cáo: chạy `python .claude/skills/report-check/texcheck.py report` (ngoặc, môi trường, `\ref`, `\cite`). Máy không có LaTeX, biên dịch thật trên Overleaf.
4. Sửa Docker/triển khai: build lại từ đầu và mở được trang đăng nhập.
5. Cập nhật `roadmap.md` nếu việc vừa làm nằm trong roadmap.
