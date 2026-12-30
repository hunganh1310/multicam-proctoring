# Kiến trúc

## Luồng dữ liệu

```
Webcam (trình duyệt PC)  ─┐  WS /ws/cam/{attempt}/main   (JPEG + header 20 byte, ts đã đồng bộ)
Điện thoại (qua QR)      ─┤  WS /ws/cam/{attempt}/side
                          ▼
  AttemptProcessor.push_frame → RingBuffer 12 s / camera
                          │  loop @ pipeline_hz (5 Hz)
  FrameSynchronizer.latest() → SyncedSet (khung gần nhất, dung sai 200 ms, stale 2 s)
                          ▼
  Analyzer.analyze(cam, frame, prev) → CameraObservation (faces, pose, hands, objects, feats)
     YuNet+SFace (face.py) · FaceLandmarker→yaw/pitch/roll · HandLandmarker (landmarks.py) · YOLO11n ONNX Runtime, chỉ người/điện thoại/sách (objects.py) · tay chỉ chạy ở camera phụ · quá tải thì giãn lịch (LoadGovernor)
     derive_features() → feats: person_present, face_present, n_people, phone, book, yaw, pitch,
                         n_hands, holding_object,
                         gaze_x, gaze_y, gaze_down, eyes_closed, yaw_eff, pitch_eff (đầu + mắt), mouth_open, mouth_moving
                          ▼
  RiskEngine.update(ts, {main: obs, side: obs})
     mỗi Rule.evidence → {cam: True/False/None} → level 2/1/0.5 → thời gian tích lũy ≥ t_multi/t_single/t_contested
     → Alert (bắt đầu) / alert_end; sự kiện tức thời: IDENTITY_MISMATCH, TAB_SWITCH, FULLSCREEN_EXIT, CAMERA_LOST
                          ▼
  ProctorService: lưu Event (SQLite khi dev/test, PostgreSQL trong docker-compose.yml qua PROCTOR_DATABASE_URL) · EvidenceRecorder (ảnh ghép + clip [−5 s, +3 s] 5 fps) · broadcast WS /ws/proctor
```

## Module

| Đường dẫn | Vai trò |
|---|---|
| `backend/app/config.py` | Settings, biến môi trường tiền tố `PROCTOR_` |
| `backend/app/models.py` | User, Exam, Question, ExamCandidate, Attempt, Answer, Event |
| `backend/app/routers/` | `auth`, `proctor` (CRUD ca thi/câu hỏi/thí sinh, duyệt sự kiện, dừng bài thi), `common` (`finish_attempt`: kết thúc lượt thi, dùng chung cho nộp bài và đình chỉ), `candidate` (vào thi, xác thực mặt, làm bài, phone token), `system` (time, file bằng chứng), `ws` |
| `backend/app/streaming/` | `frames` (gói tin, RingBuffer), `sync` (đồng bộ, ước lượng offset), `processor` (vòng xử lý mỗi lượt thi), `pause` (`PauseState`: nguồn sự thật duy nhất về tạm dừng), `devices` (`DeviceWatch`: mất thiết bị > 5 s, rớt mạng > 15 s), `outbox` (hàng gửi riêng của mỗi giám thị), `service` (singleton, nạp mô hình, broadcast, live preview, khôi phục giám sát khi khởi động lại) |
| `backend/app/cv/` | `analyzer` (lịch chạy + đặc trưng), `face`, `landmarks`, `objects`, `types` |
| `backend/app/risk/` | `rules` (bảng luật + hàm evidence), `engine` (máy trạng thái thời gian, điểm rủi ro) |
| `backend/app/evidence/recorder.py` | ảnh chú thích, clip mp4 + WAV, ghi khung thô cho dataset |
| `backend/app/audio/` | `codec` (μ-law), `buffer` (gói AUD1, ring 12 s, WAV), `analysis` (dBFS + webrtcvad), `monitor` (LOUD_NOISE/LOUD_SPEECH/OTHER_VOICE/MIC_LOST; chỉ đề nghị dừng/tiếp tục, `processor` đổi trạng thái), `synth` (tín hiệu thử) |
| `backend/eval/` | `dataset` (đọc kịch bản), `run_offline` (trích quan sát 1 lần → chạy engine main vs main+side), `evaluate` (P/R/F1, FA/phút, bảng LaTeX) |
| `backend/scripts/` | `download_models` (tải + xuất YOLO sang ONNX), `gen_cert`, `simulate_client`, `weak_network_proxy` (giả lập mạng yếu), `train_yolo` |
| `frontend/src/lib/` | `api` (REST + `EVENT_LABELS`), `streamer` (CameraStreamer, đồng bộ đồng hồ), `candidateSession`, `proctorSocket` |
| `frontend/src/pages/` | `candidate/{Home,PreCheck,ExamRoom}`, `phone/PhoneCam`, `proctor/{Home,ExamEdit,Monitor,AttemptView}` |

## Điểm rủi ro

Điểm sự kiện = `SEVERITY_WEIGHT` (high 25 / medium 12 / low 5) × 1.3 nếu đa góc (`confirmed_multi_view`). Điểm lượt thi = tổng điểm sự kiện chưa bị bác bỏ, tối đa 100 (`service._risk_from_db`).

## Sửa cái gì ở đâu

- **Luật mới / ngưỡng**: `risk/rules.py` (+ đặc trưng mới ở `cv/analyzer.py::derive_features`), `tests/test_risk_engine.py`, `frontend/src/lib/api.ts::EVENT_LABELS`, `backend/eval` nhãn hợp lệ, báo cáo Chương 5 + Phụ lục B.
- **Mô hình CV mới**: thêm wrapper trong `cv/`, nạp trong `Analyzer.load` (+ warmup), thêm vào lịch `due()` và `config.py` (`*_every`), tải trong `scripts/download_models.py` và Dockerfile.
- **API mới**: router tương ứng + `schemas.py`; frontend gọi qua `lib/api.ts`.
- **Hiệu năng**: đo bằng `eval.run_offline` (bảng `hieu_nang_module.tex`); chỉnh `pipeline_hz`, `yolo_every`, `device=cuda:0` (máy có RTX 3050).
