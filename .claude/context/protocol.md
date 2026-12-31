# Giao thức truyền

## Gói khung hình camera (client → server, WS nhị phân)

`struct "<4sIdHH"` = 20 byte, theo sau là JPEG:

| Trường | Kiểu | Ý nghĩa |
|---|---|---|
| magic | 4s | `b"FRM1"` |
| seq | uint32 | số thứ tự khung |
| ts | double | thời điểm chụp **thực**, **ms theo đồng hồ server** (client đã cộng offset) |
| w, h | uint16 | kích thước ảnh |

Mã: `backend/app/streaming/frames.py` (`parse_packet`, `build_packet`), `frontend/src/lib/streamer.ts`, `backend/scripts/simulate_client.py`.

## Gói âm thanh `AUD1` (client → server, chung WS camera chính, nhị phân)

Cùng header `struct "<4sIdHH"` (20 byte), payload là **μ-law G.711 8 bit** (chuẩn: BIAS 0x84, kẹp 32635, byte đảo bit):

| Trường | Kiểu | Ý nghĩa |
|---|---|---|
| magic | 4s | `b"AUD1"` |
| seq | uint32 | số thứ tự gói âm thanh |
| ts | double | ms đồng hồ server của **mẫu đầu tiên** |
| w | uint16 | tần số lấy mẫu — **bắt buộc 8000** |
| h | uint16 | số kênh — **bắt buộc 1** |

- Mỗi gói = một mốc lưới P (200 ms = 1600 mẫu = 1600 byte), căn theo cùng lưới với camera (gói của chu kỳ `[kP − P, kP)` có `ts = (k−1)·P`). Tối đa 8000 byte/gói; sai tần số/kênh/độ dài → server bỏ qua gói. Gửi trên WS `side` → bỏ qua.
- Thu: tắt `echoCancellation`/`noiseSuppression`/`autoGainControl`; AudioWorklet hạ mẫu 8 kHz mono.
- Server: `app/audio/buffer.py` (`parse_audio_packet`, `build_audio_packet`, ring buffer 20 s), `codec.py` (bảng μ-law numpy), `analysis.py` (RMS dBFS + VAD `webrtcvad` mode 2, khung 20 ms, gói có giọng khi ≥ 50 % khung có giọng; cổng mức: < max(noise_db+6, −55) dBFS không bao giờ là giọng; thiếu thư viện → VAD năng lượng + zero-crossing + tỉ lệ dải 300–3400 Hz), `monitor.py` (luật + tạm dừng).

## Lưới thời gian chụp (đồng bộ 2 camera)

- `capture_hz` do server gửi trong `hello` (`PROCTOR_CAPTURE_HZ`, mặc định = `pipeline_hz` = 5). `P = 1000/capture_hz` ms.
- Client chụp tại mốc `k·P` theo **đồng hồ server**: `next = ceil((Date.now()+offset)/P)·P`, hẹn giờ `next − offset − Date.now()`. Hai camera cùng lưới → khung cùng mốc `k` chụp gần như đồng thời.
- Đến mốc mà khung trước chưa gửi xong / `bufferedAmount` cao → **bỏ cả mốc** (không dồn).
- Thích ứng chất lượng (frontend): bậc `[(512,0.6),(480,0.5),(384,0.5),(320,0.45)]`, mặc định và trần `(512,0.6)` (bỏ 640 để tiết kiệm băng thông); hạ bậc khi `bufferedAmount > 256 KB` hoặc bỏ ≥ 2 mốc/2 s; nâng sau 10 s ổn định; chỉ giảm fps (nhảy mốc chẵn `2P`) khi đã ở bậc thấp nhất.
- Server ghép khung theo mốc gần nhất với dung sai `sync_tolerance` = `P/2` (100 ms ở 5 Hz; ghi đè bằng `PROCTOR_SYNC_TOLERANCE_MS`).
- Hai camera có độ trễ mạng khác nhau: khung của camera nhanh được giữ lại chờ camera chậm, mức chờ tự theo chênh lệch độ trễ đo được, từ `PROCTOR_SYNC_WAIT_S` (0,5 s) tới `PROCTOR_SYNC_MAX_WAIT_S` (6 s). Hai camera cùng tới thì không chờ. Hết chờ thì ghép lỏng (khung gần nhất lệch ≤ 0,4 s, hoặc khung chưa dùng cũ hơn ≤ 1 s), không có thì camera đó là `None`. Mất webcam (im lặng > 2 s) thì camera phụ làm mốc.
- `ts` của gói: chỉ thay bằng thời điểm nhận khi ở tương lai > 1 s hoặc cũ hơn 30 s. Khung kẹt trên mạng vài giây vẫn giữ đúng thời điểm chụp.

## WS camera `/ws/cam/{attempt_id}/{main|side}`

Xác thực qua query:
- `side` từ điện thoại: `?token=<phone_token>` (không SEB).
- `side` từ webcam USB (mở ngay trong trang thi, cùng trình duyệt với webcam chính): `?ticket=<vé>`, cùng loại vé với `main`. Server suy ra nguồn từ cách xác thực: vé → `usb`, `phone_token` → `phone`.
- Mỗi lượt thi chỉ một kết nối cho mỗi camera (`main` và `side`): kết nối mới thay kết nối cũ, kết nối cũ bị đóng với mã `4410` (client dừng hẳn, không tự giành lại); không phát `CAMERA_LOST` khi thay.
- `main` (webcam trong SEB): `?ticket=<vé>` lấy từ `POST /api/candidate/attempts/{id}/ws-ticket` (vé dùng một lần, hết hạn 60 s, chỉ cấp khi request qua kiểm tra SEB). Khi `PROCTOR_SEB_ENFORCE=false` vẫn nhận `?token=<JWT thí sinh>` (luồng dev cũ).
- Từ chối: server **accept() rồi mới đóng** (để trình duyệt nhận được mã, không chỉ thấy 1006): `4400` (camera không hợp lệ), `4401` (sai xác thực / không có lượt thi), `4409` (lượt thi đã kết thúc: đã nộp hoặc bị giám thị đình chỉ — chỉ báo sau khi xác thực đúng). WS giám thị sai token cũng accept rồi đóng `4401`.

Thông điệp:
- server → client: `{"type":"hello","camera","server_ts","capture_hz","ack":true}` — camera `main` có thêm `"audio":{"codec":"mulaw","rate":8000,"channels":1,"chunk_ms":200}`; mỗi 50 khung `{"type":"stats","received","one_way_ms"}`.
  - `{"type":"ack","seq"}` sau **mỗi** khung hình nhận được. Client có từ 3 khung trở lên chưa được báo nhận thì bỏ mốc chụp (không dồn hình cũ), hạ bậc chất lượng (đường truyền có RTT nền lớn thì cho tới 5 khung); suốt 6 s không có `ack` nào về thì bỏ kết nối và nối lại, còn `ack` về dù chậm thì giữ. `hello` không có `ack` (server cũ) → chỉ dựa vào `bufferedAmount`.
- server → thí sinh (chỉ WS `main`):
  - `{"type":"warning","message"}` khi có alert (chung chung, không lộ luật).
  - `{"type":"pause","reason","reasons":[...],"pause_count","manual_resume":bool,"message"}` khi bài thi bị tạm dừng hoặc có thêm lý do dừng; cũng gửi ngay sau `hello` nếu kết nối lại lúc đang dừng. `message` tiếng Việt, ghép hướng dẫn của mọi lý do.
  - `{"type":"resume","pause_count","by":"auto"|"proctor"}` khi tiếp tục.
  - `{"type":"terminated","reason"}` (`reason` có thể null) khi giám thị dừng hẳn bài thi, ngay sau đó server đóng cả `main` lẫn `side` bằng mã `4409` (`side` không nhận thông điệp, chỉ nhận mã đóng).
- client → server (text):
  - `{"type":"ping","t0"}` → server trả `{"type":"pong","t0","ts"}`.
  - `{"type":"stats_client","tier","dropped","kbps"}` (gửi ~2 s/lần): `tier` số hoặc chuỗi ngắn (vd `"512x0.60"`), `dropped` số mốc đã bỏ (cộng dồn), `kbps` băng thông gửi. Trường phụ tuỳ chọn: `width`, `quality`, `hz`. Server lưu vào trạng thái lượt thi (`client_stats`).
  - `{"type":"camera_ended"}`: camera bị rút / ngừng quay trong khi mạng vẫn tốt.
- Mã đóng phía client: `1000` (dừng camera) và `1001` (rời trang) = **chủ động đóng**; `4000` (tự bỏ kết nối kẹt để nối lại), `1005`, `1006` = **rớt mạng**. uvicorn báo 1005 khi TCP đứt không có gói đóng nên không được coi 1005 là chủ động.

## Giám sát âm thanh

Hồ sơ hiệu chỉnh: `POST /api/attempts/{id}/audio-profile` (thí sinh, qua `require_seb`) body `{"noise_db","speech_db"}` (dBFS, mỗi giá trị ∈ [−140, 10], ngoài khoảng → 422). Server kẹp `noise_db` ∈ [−90, −35], `speech_db` ∈ [noise_db+3, −20], lưu `Attempt.audio_profile`; trả `{"ok","clamped","noise_db","speech_db","loud_db","speech_loud_db"}`. Đã nộp → 409. Chưa gửi → mặc định noise −60, speech −30 (ngưỡng ồn −20 dBFS).

Luật (`app/audio/monitor.py`, sự kiện qua `engine.instant`, `cameras=["mic"]`, `details` có `db`, `threshold_db`, `duration_s`, `since`):

| Loại | Điều kiện | Mức |
|---|---|---|
| `LOUD_NOISE` | dBFS > `loud_db` = max(speech_db+10, −20) liên tục ≥ 1,5 s (cho hụt ≤ 0,3 s) → **tạm dừng** | low |
| `LOUD_SPEECH` | VAD có giọng và dBFS > speech_db+6 trong ≥ 3 s (ngắt ≤ 0,6 s) | low |
| `OTHER_VOICE` | VAD có giọng ≥ 2 s trong khi camera chính `face_present=True` và `mouth_moving=False` (None = không biết → không tính) | medium |
| `MIC_LOST` | không nhận gói > 3 s khi đang thi và webcam còn kết nối (một lần mỗi lần mất) | medium |

Mỗi luật phát một lần mỗi giai đoạn; khi đang dừng không phát LOUD_SPEECH/OTHER_VOICE. Gói âm thanh được ghép với quan sát camera chính gần nhất (±0,6 s; chờ CV tối đa `PROCTOR_SYNC_MAX_WAIT_S` + 1 s, chỉ khi CV đang chờ camera chậm).

Bằng chứng: mọi sự kiện có clip (luật thời gian, IDENTITY_MISMATCH, sự kiện âm thanh) kèm `Event.evidence_audio` = WAV PCM16 8 kHz mono cùng khoảng clip (âm thanh: [−5 s, +3 s] quanh `alert_ts`), file `attempt_{id}/{tên}.wav` cạnh ảnh, tải qua `GET /api/files/evidence/{rel}?token=` (`audio/wav`), tự xoá theo retention như ảnh/clip. Ảnh bằng chứng sự kiện âm thanh có dải `MIC <loại> <dBFS> (thr ..) <s>`; ảnh camera chính in thêm `eff yaw/pitch` (đầu + mắt) và `gaze x,y`.

## Tạm dừng / tiếp tục

| Lý do (`reason`) | Khi nào | Ai mở lại |
|---|---|---|
| `PROCTOR` | giám thị bấm tạm dừng | giám thị |
| `CAMERA_MAIN_LOST` | webcam chính bị rút / trang bị đóng > 5 s, hoặc rớt mạng > 15 s | giám thị |
| `CAMERA_SIDE_LOST` | như trên với camera phụ, chỉ khi ca thi bắt buộc camera phụ | giám thị |
| `MIC_LOST` | không có gói âm thanh > 5 s (kể cả chưa từng có), chỉ xét khi webcam chính còn hình | giám thị |
| `LOUD_NOISE` | luật `LOUD_NOISE` | tự tiếp tục sau 5 s dưới `loud_db`; từ lần dừng **vì ồn** thứ 4 chờ giám thị |

- 5 s = `PROCTOR_DEVICE_LOST_PAUSE_S`: `camera_ended`, WS đóng chủ động (tính từ lúc server biết) hoặc mất micro. 15 s = `PROCTOR_NETWORK_LOST_PAUSE_S`: các trường hợp còn lại, tính từ gói cuối. Nếu bắt đầu làm bài / tạo bộ xử lý muộn hơn mốc đó thì tính từ lúc bắt đầu. Khi server khởi động lại, mọi lượt đang thi còn giờ được giám sát tiếp ngay, camera không nối lại thì cũng bị dừng.
- Đang dừng mà có thêm lý do: thêm vào `reasons`, phát lại thông điệp `pause`, không tăng `pause_count`, không tính lại mốc dừng. Lý do thủ công thay lý do ồn; đang dừng thủ công thì tiếng ồn không thêm lý do. `reasons` giữ tới khi tiếp tục (thiết bị nối lại không gỡ lý do, không tự mở bài thi); thứ tự như bảng, `reason` = phần tử đầu.
- `POST /api/attempts/{id}/pause` và `/resume` (giám thị, không cần body) → `{"ok","paused","pause_reason","pause_count","paused_total_s"}`. 404 không có lượt thi; 409 `NOT_IN_PROGRESS`; pause khi đang dừng thủ công → 409 `ALREADY_PAUSED` (đang dừng vì ồn thì chuyển thành `PROCTOR`); resume khi không dừng → 409 `NOT_PAUSED`; thí sinh gọi → 403.
- Resume khi thiết bị vẫn mất: vẫn tiếp tục và không dừng lại vì đúng lần mất đó; thiết bị có tín hiệu lại rồi mất lần nữa mới dừng.
- Đang dừng: đồng hồ bài thi đứng yên (`remaining_s` đã tính); `GET paper` / `PUT answers` → **409 `{"detail":"PAUSED"}`**; `submit` vẫn được. Mất WS camera chính thì thí sinh không nhận được `pause`: trang thi hỏi lại `info`.
- `info` (open/start/info): `paused`, `pause_reason`, `pause_reasons`, `pause_count`, `pause_manual`, `devices` {`main`: bool, `side`: bool | null, `mic`: bool} (đang có tín hiệu, gói cuối ≤ 2 s; `side` = null khi không bắt buộc và chưa từng nối), `terminated`, `terminate_reason`, `audio_profile` {`noise_db`, `speech_db`, `loud_db`, `speech_loud_db`, `calibrated`}. `AttemptOut`: `paused`, `pause_reason`, `pause_manual`, `pause_count`, `paused_total_s`.
- Lưu ở `Attempt.paused_at`, `paused_total_s`, `pause_count`, `noise_pause_count`, `pause_reason` (chỉ lý do chính). `paused_at` có mà `pause_reason` null (dữ liệu cũ) = `LOUD_NOISE`.
- Mã: `app/streaming/pause.py`, `app/streaming/devices.py`. Sự kiện `CAMERA_LOST` / `MIC_LOST` trong nhật ký độc lập với tạm dừng. `MIC_LOST` phát sau 3 s; `CAMERA_LOST` sau 5 s không có hình (`PROCTOR_CAMERA_LOST_EVENT_S`), hoặc khi các lần ngắt ngắn (> 1,2 s) cộng lại quá 30 s trong 60 s (`details.reason = "unstable"`, mỗi camera không dày hơn 5 phút một lần), hoặc camera vẫn gửi nhưng hình trễ quá giới hạn chờ ghép suốt 10 s (`"too_late"`).
- Gói vẫn tới nhưng không giám sát được thì KHÔNG tính là có tín hiệu, nên cũng dẫn tới `CAMERA_LOST` và tạm dừng như mất camera: ảnh gần nhất không giải mã được (`details.reason = "bad_image"`), hoặc giờ chụp trong header không tiến ít nhất 50 ms so với khung trước.

## Giám thị dừng hẳn (đình chỉ) bài thi

`POST /api/attempts/{id}/terminate` (giám thị), body `{"reason"}` không bắt buộc (body rỗng / null / chuỗi trắng → lưu null; quá 500 ký tự → 422). Dừng hẳn, không mở lại được (khác tạm dừng). Dùng được khi lượt thi `pending`/`checking`/`in_progress`, kể cả khi không còn kết nối nào (lượt bỏ dở). Trả `AttemptOut`; 404 không có lượt thi, 409 `ALREADY_ENDED` nếu đã nộp / đã đình chỉ, thí sinh gọi → 403.

- Không có trạng thái mới: `status = submitted`, điểm chấm từ đáp án đã lưu; phân biệt bằng `Attempt.terminated_at` (kèm `terminated_by`, `terminate_reason`).
- `AttemptOut`/`AttemptDetail` có `terminated`, `terminate_reason`, `terminated_at`; dòng của `GET /api/exams/{id}/results` có `terminated`, `terminate_reason`.
- Phía thí sinh (không lộ điểm): `info` (vẫn 200) và `GET /api/me/exams` có `terminated`, `terminate_reason`, `score` = null; `submit` trả `{"submitted":true,"terminated":true,"terminate_reason","score":null}`. `POST /api/me/exams/{id}/attempt`, `start`, `paper`, `answers`, `audio-profile`, `ws-ticket` → **409 `{"detail":"TERMINATED"}`** (lượt nộp bình thường giữ mã cũ).
- Sau khi đình chỉ: khung hình tới muộn bị bỏ, không ghi cảnh báo mới, không phát `CAMERA_LOST`.
- `DELETE /api/candidates/{id}` và `DELETE /api/exams/{id}` trả 409 khi còn thí sinh đang làm bài: giám thị dừng bài thi trước rồi xoá. Xoá ca thi thì dừng bộ xử lý, đóng camera và xoá file bằng chứng của mọi lượt thi trong ca.
- `PUT /api/exams/{id}/questions` và `/questions/import` trả 409 khi ca thi đã có lượt `in_progress` hoặc `submitted` (thay câu hỏi sẽ xoá đáp án đã lưu). PUT nội dung y hệt bản đang có vẫn trả 200, không đổi gì.
- `verify-face` và `candidates/{id}/photo` trả 503 kèm `Retry-After` ngay khi mô hình chưa nạp xong, không chờ.

## Đồng bộ đồng hồ (kiểu NTP)

Mỗi mẫu: `offset = ts − (t0 + t1)/2`, RTT = `t1 − t0`. Lấy trung vị offset của nửa số mẫu có RTT nhỏ nhất (`sync.estimate_offset`). Resync mỗi 15 s. Endpoint REST dự phòng: `GET /api/system/time`.

## SEB (Safe Exam Browser)

- Áp dụng khi `PROCTOR_SEB_ENFORCE=true` cho API thí sinh từ bước mở lượt thi: `POST /api/me/exams/{id}/attempt`, `/api/attempts/{id}/{info,verify-face,start,paper,answers,submit,browser-event,audio-profile}`, `/api/candidate/attempts/{id}/{consent,ws-ticket}`. Không áp dụng: đăng nhập, `GET /api/me/exams`, API điện thoại, giám thị.
- Header SEB: `X-SafeExamBrowser-ConfigKeyHash = hex(sha256(url_công_khai_không_fragment + config_key))`. URL dựng từ `X-Forwarded-Proto` + `X-Forwarded-Host` (hoặc `Host`) + raw path + query; cũng thử `PROCTOR_API_PUBLIC_URL` + path.
- Dự phòng (frontend gửi): `X-SEB-ConfigKey-JS` = `SafeExamBrowser.security.configKey` (đã băm với URL trang) + `X-SEB-Page-URL` = `location.href`; server kiểm `sha256(page_url + config_key)`, trang phải cùng origin `PROCTOR_PUBLIC_BASE_URL`.
- Sai/thiếu → `403 {"detail":"SEB_REQUIRED"}`.
- Config Key (`app/seb.py`): SHA-256 của SEB-JSON (dict plist, bỏ `originatorVersion`, khoá sắp xếp không phân biệt hoa thường, bỏ dict rỗng, không khoảng trắng, không escape). Tính từ đúng file `.seb` do `GET /api/exams/{id}/seb` sinh ra (có `browserMediaCaptureCamera=true`, `browserMediaCaptureMicrophone=true` — đổi cờ micro làm Config Key đổi, cần tải lại `.seb`); giám thị có thể ghi đè bằng key copy từ SEB Config Tool qua `PUT /api/exams/{id}` (`seb_config_key`).

## WS giám thị `/ws/proctor`

- client → server: `{"type":"subscribe","attempts":[id...],"full_rate":[id...]}` (lưới 1 fps ảnh thu nhỏ 256 px, thí sinh đang xem 5 fps ảnh gốc), thêm `"ack":true` nếu client báo nhận ảnh; gửi lại bất cứ lúc nào để đổi danh sách, không cần nối lại. `{"type":"ack","n":1}` sau mỗi ảnh nhận được. `ping`.
- Mỗi giám thị một hàng gửi riêng (`streaming/outbox.py`): cảnh báo gửi đủ và trước, `status` chỉ giữ bản mới nhất mỗi lượt thi, ảnh chỉ giữ khung mới nhất mỗi camera và ngừng gửi khi còn quá 48 KB chưa được báo nhận.
- `status`, `camera`, `verify` chỉ gửi cho người đang `subscribe` lượt thi đó. Lượt thi không nằm trong `full_rate` nhận `status` **rút gọn** (`GRID_STATUS` trong `streaming/service.py`), chỉ khi client có `ack`.
- Lúc mở trang và mỗi lần nối lại, trang giám sát lấy cảnh báo đã lỡ qua `GET /api/exams/{id}/events?limit=` (mới nhất trước, bỏ cảnh báo đã bác bỏ).
- server → client (text JSON, trường `type`):
  `alert` (sự kiện mới, có `event_id`, `label`, `severity`, `cameras` — sự kiện âm thanh là `["mic"]`, `confirmed_multi_view`, ảnh), `alert_end`, `evidence` (`clip`, **`audio`** = đường dẫn WAV, có thể null), `status`, `camera` (kết nối/mất), `verify` (độ tương đồng khuôn mặt), **`pause`** `{attempt_id, reason, reasons, pause_count, manual_resume, message, paused_total_s}`, **`resume`** `{attempt_id, pause_count, by, paused_total_s}`, `attempt` `{attempt_id, status, score?, terminated?}` (bắt đầu / nộp bài; `terminated: true` khi bị giám thị dừng).
- `status` gồm: `active`, `connected`, `side_source` (`phone` | `usb` | null, cũng có trong `info`), `fps` {cam}, `skew` {side: `mean_abs_ms`, `max_abs_ms`, `median_abs_ms`, `n`}, **`sync`** {`capture_hz`, `tolerance_ms`, `median_skew_ms`}, **`kbps`** {cam: băng thông nhận đo ở server}, **`net`** {cam: {`state`: `good`|`weak`|`lost`, `delay_ms`} hoặc null khi chưa từng nối}, **`client_stats`** {cam: `tier`, `dropped`, `kbps`, `ts`} (bỏ khi cũ hơn 30 s), `live`, `risk`, `latency_ms`, `features`, `baseline`, **`paused`**, **`pause_count`**, **`pause_reason`**, **`pause_reasons`**, **`pause_manual`**, **`devices`** (như trong `info`), **`paused_total_s`** (gồm cả lần dừng đang diễn ra), **`audio`** {`db`, `speech`, `vad_ratio`, `noise_db`, `speech_db`, `loud_db`, `speech_loud_db`, `receiving`, `kbps`, `vad`}. Cũng trả qua `GET /api/attempts/{id}/live`.
- server → client (nhị phân): ảnh xem trực tiếp `struct "<IB"` (attempt_id uint32, camera index 0=main 1=side) + JPEG.

Thí sinh nhận nhắc nhở chung `{"type":"warning","message"}` khi có alert (không lộ chi tiết luật).
