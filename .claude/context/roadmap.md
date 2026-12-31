# Roadmap

Trạng thái: `[ ]` chưa làm · `[~]` đang làm · `[x]` xong (ghi cách kiểm chứng). Không thêm việc ngoài danh sách khi chưa hỏi người dùng.

## Đợt 2 — Thi tại nhà: SEB, đồng bộ băng thông thấp, triển khai công khai (chốt 06/12/2026)

Quyết định của người dùng: SEB xác thực bằng Config Key; truyền JPEG qua WebSocket theo lưới thời gian (không WebRTC); frontend trên `vercel.app`, backend EC2 Hà Nội với tên miền `sslip.io`; bằng chứng tự xoá sau 30 ngày; ~~giữ đánh giá P/R/F1~~ (bỏ ngày 25/12/2026, xem Đợt 5).

### Hợp đồng chung (các agent phải tuân theo, đổi thì báo điều phối)

**Biến môi trường backend** (`app/config.py`)
| Biến | Mặc định dev | Production |
|---|---|---|
| `APP_ENV` (alias `PROCTOR_APP_ENV`) | `dev` | `production` |
| `PROCTOR_SECRET_KEY`, `PROCTOR_ADMIN_PASSWORD` | giá trị dev | **bắt buộc**, thiếu thì không khởi động |
| `PROCTOR_ADMIN_USER` | `giamthi` | tuỳ |
| `PROCTOR_CORS_ORIGINS` | `*` | `https://<tên>.vercel.app` (phân tách bằng dấu phẩy) |
| `PROCTOR_PUBLIC_BASE_URL` | IP LAN | `https://<tên>.vercel.app` (dùng cho link QR + startURL của `.seb`) |
| `PROCTOR_API_PUBLIC_URL` | rỗng (= cùng origin) | `https://<API_DOMAIN>` (đưa vào bộ lọc URL của `.seb`) |
| `PROCTOR_SEB_ENFORCE` | `false` | `true` |
| `PROCTOR_EVIDENCE_RETENTION_DAYS` | `30` | `30` |
| `PROCTOR_CAPTURE_HZ` | `5` | `5` (= `pipeline_hz`) |
| `PROCTOR_PORT` / host | 8443 HTTPS | 8000 HTTP, `0.0.0.0`, `proxy_headers` + `forwarded_allow_ips="*"` |

Production: `run.py` chạy HTTP, không sinh cert; lifespan chỉ tạo 1 tài khoản giám thị từ biến môi trường, không tạo thí sinh demo; `python -m app.seed` từ chối chạy. `/api/health` trả `{"status":"ok","ok":true,"models_ready":...}`.

**Biến build frontend**: `VITE_API_BASE` (vd `https://13-250-1-2.sslip.io`); rỗng = cùng origin. Mọi `fetch`, URL bằng chứng/ảnh và WebSocket đều dựng từ biến này.

**Lưới thời gian chụp (đồng bộ 2 camera)**
- Server gửi trong thông điệp `hello` của WS camera: `{"type":"hello","camera","server_ts","capture_hz":5}`.
- Client chụp tại các mốc `k·P` theo **đồng hồ server** (`P = 1000/capture_hz` ms): mốc kế tiếp `next = ceil((Date.now()+offset)/P)·P`, hẹn giờ `next − offset − Date.now()`. Hai camera dùng cùng lưới nên khung cùng mốc `k` chụp gần như cùng lúc; lệch chỉ còn sai số đồng hồ + độ trễ chụp.
- `ts` trong header gói = thời điểm chụp thực (ms, đồng hồ server). Header 20 byte giữ nguyên.
- Đến mốc mà khung trước chưa gửi xong / `bufferedAmount` cao → **bỏ cả mốc đó** (không dồn), để không lệch pha.
- Thích ứng chất lượng (mỗi camera tự làm): bậc `[(512, 0.6), (480, 0.5), (384, 0.5), (320, 0.45)]` (chiều rộng px, chất lượng JPEG); mặc định bậc `(512, 0.6)`. Hạ bậc khi `bufferedAmount > 256 KB` hoặc bỏ ≥ 2 mốc trong 2 s; nâng bậc sau 10 s ổn định. Giảm chất lượng **trước**, chỉ giảm fps khi đã ở bậc thấp nhất (khi đó nhảy mốc chẵn `2P` cho cả lưới, vẫn thẳng hàng). Thống kê gửi lên qua `{"type":"stats_client","tier","dropped","kbps"}` (text) để giám thị thấy.
- Server: `sync_tolerance_ms` = `P/2` (100 ms); `FrameSynchronizer` ghép theo mốc gần nhất; trạng thái lượt thi có thêm độ lệch đồng bộ trung vị + kbps mỗi camera.
- Ước tính băng thông: 512×384 q0.6 ≈ 18–25 KB/khung × 5 fps ≈ 0,7–1 Mbps mỗi camera (trước đây 8 fps × 640 px ≈ 2,5 Mbps mỗi camera).

**SEB**
- `Exam` thêm `seb_config_key` (hex 64, có thể null) và `seb_quit_password` (tuỳ chọn). Endpoint giám thị `GET /api/exams/{id}/seb` trả file `.seb` (XML plist, không mã hoá) gồm `startURL = {PUBLIC_BASE_URL}/candidate`, cho phép camera, bộ lọc URL cho origin frontend + API, `sendBrowserExamKey=true`; server tính Config Key từ đúng nội dung đó theo đặc tả SEB và lưu vào ca thi. Giám thị có thể ghi đè bằng Config Key copy từ SEB Config Tool (`PUT /api/exams/{id}` trường `seb_config_key`).
- Kiểm tra: `X-SafeExamBrowser-ConfigKeyHash == sha256(url_công_khai_không_fragment + config_key)`; URL dựng từ `X-Forwarded-Proto/Host`. Dự phòng: frontend gửi `X-SEB-ConfigKey-JS` (từ `SafeExamBrowser.security.configKey`) + `X-SEB-Page-URL`.
- Áp dụng cho API thí sinh từ bước mở lượt thi trở đi (open/info/verify/start/paper/answers/submit/browser-event). WS camera chính: lấy vé ngắn hạn `POST /api/candidate/attempts/{id}/ws-ticket` (đã qua kiểm tra SEB, hết hạn 60 s, dùng một lần) rồi mở WS `?ticket=`. Camera điện thoại vẫn dùng `phone_token`, không SEB.
- Lỗi SEB trả `403 {"detail":"SEB_REQUIRED"}` để frontend hiện hướng dẫn tải `.seb`.

**Đồng ý & lưu trữ**
- `Attempt.consent_at` (datetime null). `POST /api/candidate/attempts/{id}/consent`; `start` từ chối nếu chưa đồng ý.
- Tác vụ nền mỗi giờ: xoá ảnh/clip/khung thô có tuổi > `EVIDENCE_RETENTION_DAYS`, đặt `evidence_image/clip` của Event về null (giữ bản ghi sự kiện).
- DB SQLite cũ: thêm hàm migrate nhẹ (`ALTER TABLE ADD COLUMN` nếu thiếu) chạy trong `init_db`.

**Đăng nhập**: giới hạn 5 lần sai / 5 phút theo IP+username (bộ nhớ trong), trả 429.

### Công việc

| # | Việc | Agent | Phụ thuộc | Trạng thái |
|---|---|---|---|---|
| 1 | Cấu hình production, CORS, proxy headers, health, seed an toàn | backend-api | — | [x] pytest (test_api) + chạy APP_ENV=production :8012, health/CORS/429 OK, seed bị chặn |
| 2 | SEB: `.seb`, Config Key, middleware, vé WS | backend-api | — | [x] test_seb + production: 403 SEB_REQUIRED, header qua X-Forwarded-* và JS fallback OK; chưa thử SEB thật |
| 3 | Lưới thời gian phía server (`hello.capture_hz`, tolerance, stats) + `simulate_client.py` chụp theo lưới, gửi header SEB khi cần | backend-api | — | [x] simulate_client 2 video 35 s: 5 Hz, lệch trung vị 0 ms, 6 cảnh báo; chạy lại với SEB bật + --seb-key OK |
| 4 | Đồng ý + tự xoá bằng chứng + migrate + giới hạn đăng nhập | backend-api | — | [x] test_api (consent, retention, migrate, limiter) |
| 5 | `docker-compose.prod.yml`, `deploy/Caddyfile`, `deploy/deploy.sh`, `.env.example`, Dockerfile CMD | deployer | hợp đồng env | [x] YAML parse + bash -n OK; đã build image và chạy thật 25/12/2026 (Đợt 5) |
| 6 | Frontend: `VITE_API_BASE`, lưới chụp + thích ứng, màn hình đồng ý, xử lý `SEB_REQUIRED`, tải `.seb`/nhập Config Key, hiện kbps/lệch đồng bộ, `vercel.json` | frontend | 1–4 | [x] npm run build; build VITE_API_BASE + grep dist; lưới 2 camera giả lập 59/59 khung cùng mốc, giả lập nghẽn hạ bậc đúng. Chưa thử SEB thật/Safari iOS |
| 7 | Kiểm chứng end-to-end (dev, SEB tắt; và SEB bật bằng header giả lập) | e2e-verifier | 1–6 | [ ] |
| 8 | Cập nhật báo cáo: kiến trúc triển khai, SEB, lưới đồng bộ, băng thông | report-writer | 7 | [x] report-writer cập nhật Ch1–6, phụ lục; 23/12/2026: đối chiếu lại với code, điền số đo thật, thêm ảnh giao diện; biên dịch 103 trang không lỗi, texcheck OK, còn 15 TODO chờ dữ liệu/thiết bị thật |

### Người dùng tự làm
- Tạo hạ tầng AWS + project Vercel theo `deployment.md`; cài SEB (Windows/macOS) để thử file `.seb` thật.

## Đợt 3 — Đầu/mắt/tay + giám sát âm thanh (chốt 06/12/2026)

Quyết định người dùng: CV tập trung **đầu, mắt (hướng nhìn), cử chỉ tay** (nhìn xuống đùi thì đầu + mắt cùng nhìn xuống). Bắt buộc bật mic; **cho phép đọc nhỏ** câu hỏi (khác Kryterion/Pearson vốn cấm nói hẳn — ghi rõ trong báo cáo); ồn quá lớn → **tự tạm dừng, tự tiếp tục**; âm thanh **gửi về server** xử lý.

### Hợp đồng âm thanh
- **Thu**: mic máy tính (trong SEB; `.seb` phải đặt `browserMediaCaptureMicrophone=true`), tắt echoCancellation/noiseSuppression/autoGainControl để đo độ to trung thực. AudioWorklet hạ mẫu 8 kHz mono, mã hoá μ-law 8 bit (64 kbps).
- **Truyền**: chung WS camera chính, gói nhị phân cùng header `<4sIdHH>` nhưng magic `b"AUD1"`: `seq`, `ts` = ms đồng hồ server của mẫu đầu tiên, `w` = tần số lấy mẫu (8000), `h` = số kênh (1); payload μ-law. Mỗi gói = một mốc lưới P (200 ms = 1600 mẫu), căn theo cùng lưới thời gian với camera.
- **Hiệu chỉnh** (bước kiểm tra thiết bị): 3 s im lặng → `noise_db`; thí sinh đọc nhỏ một câu mẫu → `speech_db`. `POST /api/attempts/{id}/audio-profile` lưu vào Attempt (`audio_profile` JSON).
- **Phân tích server** (mỗi gói): RMS dBFS + VAD (webrtcvad hoặc tương đương nhẹ).
  - `LOUD_NOISE`: độ to > max(speech_db + 10 dB, −20 dBFS) liên tục ≥ 1,5 s → **tạm dừng** bài thi.
  - `LOUD_SPEECH`: có giọng nói to hơn speech_db + 6 dB ≥ 3 s → sự kiện low + nhắc thí sinh nói nhỏ.
  - `OTHER_VOICE`: VAD có giọng ≥ 2 s trong khi camera chính thấy mặt và `mouth_moving=False` → sự kiện medium (người khác nói / phát âm thanh). Có giọng + miệng mấp máy + độ to ≤ ngưỡng = đọc nhỏ, hợp lệ.
  - `MIC_LOST`: không nhận gói âm thanh > 3 s khi đang thi → sự kiện.
- **Tạm dừng**: Attempt có `paused_at`, `paused_total_s`, `pause_count`. Khi dừng: đồng hồ dừng (hạn nộp lùi thêm `paused_total_s`), `paper/answers` trả 409 `PAUSED`, gửi WS thí sinh `{"type":"pause","reason"}`; tự tiếp tục sau 5 s dưới ngưỡng (`{"type":"resume"}`). Từ lần thứ 4 trở đi chờ giám thị `POST /api/attempts/{id}/resume`. Status giám thị có `paused`, `pause_count`, `audio {db, speech, noise_db, speech_db}`.
- **Bằng chứng**: sự kiện âm thanh lưu đoạn WAV [−5 s, +3 s]; sự kiện hình ảnh cũng kèm âm thanh cùng khoảng nếu có. Giám thị nghe được trong AttemptView.
- Màn hình đồng ý phải nêu thu âm micro.

| # | Việc | Agent | Phụ thuộc | Trạng thái |
|---|---|---|---|---|
| 9 | Hướng nhìn mắt, LOOK_DOWN/LOOK_AWAY đầu+mắt, đặc trưng miệng | cv-pipeline | — | [x] 50 test pass; đo Face Landmarker có blendshapes ~7 ms; sửa lỗi dấu pitch có sẵn. Ngưỡng chưa hiệu chỉnh trên dữ liệu thật |
| 10 | Âm thanh phía server: gói AUD1, phân tích, luật âm thanh, tạm dừng/tiếp tục, clip WAV, `.seb` bật mic, simulate_client gửi âm thanh từ file | backend-api | 9 | [x] 72 test pass; E2E --audio-synth: dừng/tiếp tục, WAV, bù thời gian. Ngưỡng chưa thử mic thật |
| 11 | Frontend: thu mic + μ-law theo lưới, hiệu chỉnh âm thanh, lớp phủ tạm dừng, nghe clip, nhãn sự kiện mới, đồng ý có micro | frontend | 6, 10 | [x] npm run build; μ-law khớp 65536/65536 giá trị; gói AUD1 đúng lưới; backend nhận audio.receiving=true. Chưa thử mic thật/SEB, nhánh tạm dừng chưa E2E |
| 12 | Kiểm chứng E2E + cập nhật báo cáo | e2e-verifier, report-writer | 9–11 | [~] E2E backend PASS (dev + production cục bộ, SEB giả lập header); UI chưa xem bằng trình duyệt; báo cáo đã cập nhật (nhánh report/home-exam-update) |

## Đợt 4 — Camera phụ bằng webcam USB (người dùng yêu cầu 16/12/2026)

| # | Việc | Trạng thái |
|---|---|---|
| 13 | Chọn camera phụ: điện thoại (QR) hoặc webcam USB cắm vào máy tính; webcam USB chạy trong trang thi, dùng vé WS, đặt mép bàn ngay trên PreCheck; mỗi lúc một nguồn (4410) | [x] 82 test pass, npm run build; Edge + 2 webcam giả lập: 5 fps mỗi camera, lệch trung vị ~2 ms, đổi nguồn USB ↔ điện thoại, tải lại trang, rút/cắm lại (giả lập sự kiện). Chưa thử webcam USB thật và SEB thật |

## Đợt 5 — Chạy hoàn thiện + hướng dẫn deploy (25/12/2026)

Quyết định của người dùng: **bỏ các chỉ số đánh giá P/R/F1**; chỉ cần ứng dụng chạy trọn vẹn và cảnh báo hoạt động. Công cụ `backend/eval` giữ lại, không bắt buộc chạy.

- [x] Điểm không lưu khi nộp bài (`candidate.py`) — `test_submit_persists_score`; trình duyệt: nộp đúng 2/2 hiện điểm 10.
- [x] Khởi động lại server giữa giờ thi thì giám sát không chạy tiếp (`service.py get_processor`) — `test_monitoring_resumes_after_server_restart`; container production: restart giữa giờ, camera tự nối lại, cảnh báo Vắng mặt vẫn phát.
- [x] Đề tải chậm/lỗi mạng thì trang thi tự nộp bài trắng (`ExamRoom.tsx`) — trình duyệt với đề chậm 3 s và 2 lần lỗi mạng.
- [x] Báo nhầm "Tay dưới gầm bàn" khi camera phụ chưa từng thấy tay (`rules.py`, `engine.py`) — 2 test mới.
- [x] Màn hình đồng ý: bỏ "giọng đọc", sửa dấu cách.
- [x] Chốt phiên bản thư viện (`requirements.txt`, `Dockerfile`). Bản không chốt kéo mediapipe 1.5.0 và báo nhầm tay 2 lần trong cùng kịch bản; bản chốt (1.2.3) không báo nhầm.
- [x] Build image + chạy `docker-compose.prod.yml` thật (Docker Desktop, Caddy cert nội bộ, trang tĩnh khác origin): đủ 6 cảnh báo của kịch bản giả lập (ABSENT, MULTI_PERSON, PHONE, BOOK, LOUD_NOISE, OTHER_VOICE), không thừa, có ảnh/clip/WAV; thêm CAMERA_LOST khi đóng điện thoại. `backup.sh` và lệnh đổi mật khẩu trong `DEPLOY.md` chạy đúng.
- [x] `DEPLOY.md` ở gốc repo (đã xoá sau khi triển khai xong, còn trong git ở commit 7ab0535): hướng dẫn AWS + Vercel từng bước, có bảng số thí sinh theo số CPU (khoảng 4 thí sinh cùng lúc; 8 CPU không giúp thêm vì dùng chung mô hình).
- [x] Báo cáo: bỏ phần chỉ số, đổi ca 11 thành "Đạt", cập nhật luật và số test. Sửa thẳng `report/` ngày 29/12/2026 (người dùng: không cần đồng bộ Overleaf nữa), xem Đợt 9.
- [x] Người dùng tạo AWS/Vercel và triển khai xong (`/api/health` trả `models_ready: true` ngày 25/12/2026).
- [ ] Người dùng: thử SEB thật, micro thật, điện thoại thật.

## Đợt 6 — Quản lý thí sinh (người dùng yêu cầu 25/12/2026)

- [x] Trang `/proctor/candidates` + `PUT`/`DELETE /api/candidates/{id}`: xem, tìm, thêm, sửa họ tên, đặt lại mật khẩu, tải ảnh, xoá (kèm bài làm, bằng chứng, ảnh khuôn mặt; chặn khi đang làm bài). JWT kèm username để token của tài khoản đã xoá không dùng được cho tài khoản mới trùng id (mọi người phải đăng nhập lại sau khi cập nhật). Kiểm chứng: 93 test pass, `npm run build`, chạy server thật với mô hình CV + Edge headless.
- [x] Lượt thi bị bỏ dở kẹt ở `in_progress`: mất thiết bị thì tự tạm dừng, giám thị bấm **Kết thúc bài thi** là xong (Đợt 7).
- [ ] CI (GitHub Actions chạy pytest + build frontend). Chờ người dùng quyết định.

## Đợt 7 — Bỏ mép bàn, tạm dừng/tiếp tục bài thi (người dùng yêu cầu 25/12/2026)

- [x] Bỏ mép bàn và 3 cảnh báo HANDS_OFF_DESK, HAND_NEAR_FACE, HOLDING_OBJECT (sự kiện cũ vẫn hiện đúng tên). Camera phụ chỉ cần đặt bên cạnh, thấy đầu, thân, hai tay. Ngưỡng các luật khác giữ nguyên. Cột `attempts.desk_line` giữ trong model vì CSDL cũ NOT NULL.
- [x] Giám thị tạm dừng / tiếp tục bất kỳ thí sinh nào (khung bằng chứng, khung trực tiếp, ô Monitor), không cần lý do hay xác nhận. "Kết thúc bài thi" chỉ hiện khi đang tạm dừng.
- [x] Mất webcam, camera phụ bắt buộc hoặc micro > 5 s (`PROCTOR_DEVICE_LOST_PAUSE_S`) → tự tạm dừng, chỉ giám thị cho tiếp tục. Thí sinh thấy lý do và cách khắc phục mỗi lần dừng.
- [ ] Người dùng: thử rút dây webcam USB thật, iPhone (Safari), SEB thật.
- [x] Báo cáo: bỏ mép bàn và 3 luật ở Chương 5, sửa cách đặt camera ở Phụ lục B, thêm tạm dừng/tiếp tục (29/12/2026).

## Đợt 8 — Mạng yếu, giảm tải model, gọn giao diện giám thị (người dùng yêu cầu 27/12/2026, chọn "gói 2")

- [x] Ghép hai camera có độ trễ khác nhau (`sync.py`), mất một camera vẫn phân tích camera còn lại; khoảng trống do mạng chỉ tính 0,5 s vào thời gian vi phạm (`engine.py`).
- [x] Client bỏ mốc theo `ack` của server, không dồn hình cũ; mỗi giám thị một hàng gửi riêng (`outbox.py`), lưới nhận ảnh thu nhỏ và trạng thái rút gọn.
- [x] Rớt mạng 15 s, rút thiết bị / đóng trang 5 s mới tự tạm dừng.
- [x] YOLO chạy ONNX Runtime, chỉ người / điện thoại / sách (cùng kết quả với PyTorch trên 52 ảnh); nhận diện tay chỉ ở camera phụ; tự giãn lịch khi quá tải.
- [x] Trang giám thị: ô gọn, nhật ký mới nhất ở trên cùng, gộp cảnh báo trùng, số liệu kỹ thuật thu gọn, ảnh và video chỉ tải khi bấm.
- Kiểm chứng: 188 test; `npm run build`; `simulate_client.py` qua `scripts/weak_network_proxy.py --kbps 450 --delay 60 --jitter 200 --stall 12:3`, cũ → mới: đủ 2 góc 66 % → 81 %, trễ xử lý trung bình 1417 → 883 ms, trễ hàng gửi giám thị 4659 → 890 ms, sự kiện mất camera/micro giả 10 → 0; trang giám thị mở bằng Edge headless. Video thử là ảnh tĩnh ghép, chưa phải người thật.
- [ ] Build lại image Docker (đổi `requirements.txt`, `download_models.py` xuất ONNX) rồi triển khai backend và frontend cùng lúc.
- [ ] Người dùng: thử mạng yếu thật với webcam + điện thoại.
- [ ] Nhận diện giấy rời: cần dữ liệu tự quay để huấn luyện, người dùng hoãn.
- [x] Luật PHONE có thể báo từ một lần YOLO nhận nhầm (sửa ở Đợt 9).
- [x] Báo cáo Chương 5: cách ghép khung, luật khoảng trống, ngưỡng tin timestamp, YOLO ONNX 3 lớp (29/12/2026).

## Đợt 9 — Sửa lỗi sau review toàn hệ thống (người dùng yêu cầu 29/12/2026)

- [x] Ảnh hỏng ở một camera tắt nhận diện cả hai; giờ chụp đứng yên làm server ngừng phân tích: nay tính là mất camera (cảnh báo sau 5 s, tạm dừng sau 15 s) — `test_monitoring_gaps.py`.
- [x] Lưu câu hỏi khi đã có người thi xoá hết đáp án: nay 409. Xoá ca thi khi đang có người thi: 409; xoá xong không còn bộ xử lý / file cũ cho lượt thi trùng id — `test_api.py`.
- [x] Xác thực mặt không còn chặn event loop — `test_api.py`, đo lại bằng script.
- [x] Cảnh báo chỉ phát khi vòng hiện tại còn thấy dấu hiệu; webcam thấy mặt thì không báo ABSENT vì camera phụ, đổi thành `SIDE_NO_VIEW` (low, 15 s) — `test_risk_engine.py`.
- [x] Luật mới `FACE_HIDDEN` (medium, 8 s): webcam thấy người nhưng không thấy mặt.
- [ ] Trước khi thi thật (đã phát hiện, chưa sửa): token điện thoại dùng lại được; một tài khoản nhiều máy; ảnh JPEG nén quá lớn; tư thế chuẩn lấy trong 2 s đầu dễ bị lệch; khuôn mặt tự đăng ký; ảnh khuôn mặt không tự xoá; mở camera trước khi đồng ý; đáp án chưa gửi mất khi tải lại trang; hết giờ mà client im lặng thì không tự nộp.
- [x] Báo cáo: cập nhật Chương 1–6, phụ lục, 7 ảnh giao diện theo Đợt 5–9 (29/12/2026). Số liệu đo lại trên laptop: hiệu năng, chịu tải tới 16 thí sinh, YOLO ONNX so với PyTorch, 9 loại cảnh báo đúng một lần trên server thật với thí sinh giả lập. Kiểm chứng: texcheck OK, biên dịch thử bằng TinyTeX 110 trang không lỗi; còn 9 `\TODO` chờ thiết bị thật, thông số AWS và học hàm GVHD.
- [ ] Người dùng: thử `FACE_HIDDEN` với người thật (viết nháp cúi sâu, đeo khẩu trang, thiếu sáng).

## Đợt 1 — Hệ thống cơ bản + báo cáo (xong 27/11/2026)
- [x] Hệ thống 2 camera end-to-end, 16 test, báo cáo đủ chương (còn 34 `\TODO` chờ số liệu thật).
