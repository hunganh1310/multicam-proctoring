# Bộ dữ liệu thử nghiệm và quy trình đánh giá

## 1. Thu thập video theo kịch bản

Mỗi **kịch bản** (scenario) là một lần quay 2–5 phút bằng hai camera cùng lúc:

- `main`: webcam laptop chính diện (như khi làm bài).
- `side`: điện thoại hoặc webcam rời đặt bên cạnh, thấy đầu, thân và hai tay.

Hai cách thu:

**Cách A – qua chính hệ thống (khuyến nghị, đồng bộ tự động):** tạo ca thi, tick *"Ghi toàn bộ
khung hình"*, thí sinh làm bài bình thường. Khung hình được lưu trong
`backend/data/recordings/attempt_<id>_<thời gian>/` (`main.csv`, `side.csv` + ảnh JPEG,
timestamp đã quy về đồng hồ server). Chép thư mục đó vào `data/eval/<tên>` và thêm `labels.csv`.

**Cách B – quay bằng ứng dụng camera:** lưu `main.mp4`, `side.mp4`. Đầu video **vỗ tay một
cái trước cả hai camera** để đồng bộ; đo thời điểm vỗ tay ở hai video (t_main, t_side) và ghi
`side_offset_s = t_main - t_side` vào `meta.json`:

```json
{"side_offset_s": 0.0, "note": "Phòng 1, ánh sáng tự nhiên"}
```

`meta.json` cũ còn khoá `desk_line` (mép bàn, đã bỏ) vẫn đọc được, giá trị bị bỏ qua.

### Danh sách hành vi và kịch bản gợi ý

| Mã nhãn | Hành vi | Cách diễn |
|---|---|---|
| `ABSENT` | Rời khỏi chỗ ngồi | Đứng dậy đi khỏi khung hình ≥ 8 s |
| `MULTI_PERSON` | Người thứ hai | Một người khác bước vào phía sau/bên cạnh |
| `PHONE` | Dùng điện thoại | Cầm điện thoại xem trên bàn / dưới bàn |
| `BOOK` | Xem sách/tài liệu | Mở sách, tờ giấy ghi chú trên bàn |
| `LOOK_DOWN` | Nhìn xuống dưới bàn/đùi lâu | Cúi đầu và/hoặc liếc mắt xuống bàn/đùi ≥ 6 s |
| `LOOK_AWAY` | Quay đầu/liếc mắt ra ngoài lâu | Quay đầu hoặc chỉ liếc mắt sang trái/phải, nhìn lên ≥ 5 s |
| `GAZE_REPEATED` | Liếc mắt ra ngoài lặp lại | Liếc nhanh (0,3–2 s) sang bên hoặc xuống rồi quay lại màn hình, ≥ 5 lần trong 30 s; gán nhãn cả đoạn |
| `FACE_HIDDEN` | Không thấy mặt thí sinh | Quay lưng, che mặt hoặc cúi gập đầu ≥ 9 s, người vẫn trong hình webcam |
| `SIDE_NO_VIEW` | Camera phụ không thấy thí sinh | Xoay camera phụ ra chỗ khác ≥ 16 s, vẫn ngồi trước webcam |

`FACE_HIDDEN` và `SIDE_NO_VIEW` thêm sau khi chốt kịch bản quay nên `eval/kich_ban` chưa có động tác riêng.

Các luật `HANDS_OFF_DESK`, `HAND_NEAR_FACE`, `HOLDING_OBJECT` đã bỏ: nhãn của chúng trong `labels.csv` cũ
được bỏ qua khi đánh giá, không tính là bỏ sót. Cầm điện thoại/sách vẫn gắn nhãn `PHONE`/`BOOK`.

Lưu ý: từ phiên bản dùng hướng nhìn mắt, nhìn xuống tách khỏi `LOOK_AWAY` thành `LOOK_DOWN`
(góc tổng hợp = góc đầu + góc mắt, so với tư thế chuẩn 10 mẫu đầu). Nhãn cũ dạng `LOOK_AWAY`
cho đoạn cúi xuống cần đổi thành `LOOK_DOWN`. Đổi đặc trưng trong `cv/` (gaze, miệng) thì phải
chạy lại `run_offline` **không** `--reuse` vì `obs.pkl` cũ không có `gaze_*`/`yaw_eff`/`pitch_eff`
(khi thiếu, luật tự lùi về chỉ dùng góc đầu).

Đoạn bình thường nên có cho `LOOK_DOWN`: nhìn bàn phím, viết giấy nháp với hai tay thấy rõ
(camera phụ phải thấy được hai tay để phản bác).

Mỗi kịch bản nên có **cả các đoạn "bình thường dễ gây nhầm"** để đo báo động nhầm: cúi xuống
nghĩ, chống cằm, uống nước, gãi đầu, nhìn lên trần nhà suy nghĩ, ánh sáng thay đổi...
Gợi ý tối thiểu: 10 kịch bản × 3 phút, mỗi hành vi xuất hiện ≥ 8 lần, ≥ 2 người diễn, ≥ 2 bối cảnh.

### Gán nhãn – `labels.csv`

Thời gian tính bằng giây theo trục của camera chính (với cách A: tính từ khung hình đầu tiên).

```csv
type,start,end
PHONE,35.0,48.5
LOOK_AWAY,62.0,70.0
ABSENT,120.0,135.0
```

Gán nhãn nhanh: mở video bằng VLC/mpv, ghi lại thời điểm bắt đầu/kết thúc từng hành vi.

## 2. Chạy đánh giá

```powershell
cd backend
.venv\Scripts\python -m eval.run_offline data/eval/s01 data/eval/s02 ...   # chạy CV 1 lần, risk engine 2 cấu hình
.venv\Scripts\python -m eval.evaluate eval/results --latex ../report/Bang
```

`run_offline` chạy pipeline CV một lần trên cả hai camera rồi chạy risk engine hai lần
(`main` = chỉ webcam, `main+side` = cả hai) trên cùng chuỗi quan sát, nên phép so sánh
1 camera / 2 camera chỉ khác nhau ở phần kết hợp đa góc nhìn. Thêm `--reuse` để chỉnh luật
rồi chạy lại mà không phải chạy lại CV.

`evaluate` sinh `summary.md`, `summary.json` và các bảng LaTeX (`ket_qua_prf.tex`,
`ket_qua_fa.tex`, `hieu_nang_module.tex`) được `\input` thẳng vào Chương 4 của báo cáo.

## 3. Đo hiệu năng trực tuyến

```powershell
.venv\Scripts\python scripts/simulate_client.py --user sv01 --exam 1 --main data/eval/s01/main.mp4 --side data/eval/s01/side.mp4
```

Trong lúc chạy, `GET /api/attempts/<id>/live` (đăng nhập giám thị) trả về FPS từng camera,
độ lệch đồng bộ giữa hai camera, độ trễ xử lý và thời gian từng module.
