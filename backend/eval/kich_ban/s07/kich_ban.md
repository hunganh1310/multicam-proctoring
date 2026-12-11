# Kịch bản s07 — người diễn C

- **Bối cảnh:** Phòng 1, ánh sáng ban ngày, đeo kính
- **Ghi chú:** Ngồi làm bài như thi thật
- **Thời lượng:** 3:40 (220 s)
- **Chuẩn bị:** giấy + bút, người phụ, sách/vở, điện thoại thứ hai

Mốc 0:00 = lúc thí sinh **vỗ tay một cái** (cả hai camera phải thấy). Trong các đoạn *làm bài bình thường*: nhìn màn hình, tay trên bàn/bàn phím, không làm gì thêm.

Chạy lời nhắc tự động: `python -m eval.kich_ban cue s07`

| Thời gian | Động tác | Cách làm | Nhãn |
|---|---|---|---|
| 0:00–0:20 | *Nhìn thẳng màn hình, giữ yên (lấy tư thế chuẩn)* | | |
| 0:20–0:28 | **Tay lên tai** | Một tay áp lên tai như đang nghe tai nghe; mắt nhìn màn hình. | `HAND_NEAR_FACE` |
| 0:28–0:37 | *Làm bài bình thường* | | |
| 0:37–0:43 | **Chống cằm** | Một tay chống cằm, mắt nhìn màn hình. | *(gây nhầm — không nhãn)* |
| 0:43–0:55 | *Làm bài bình thường* | | |
| 0:55–1:05 | **Mở sách trên bàn** | Đặt quyển sách mở trên bàn cạnh laptop (phía camera điện thoại thấy rõ), buông tay, liếc mắt đọc. | `BOOK` |
| 1:05–1:17 | *Làm bài bình thường* | | |
| 1:17–1:25 | **Cầm điện thoại xem** | Cầm điện thoại giơ lên cạnh màn hình (ngang tầm mắt), nhìn vào điện thoại; đầu gần như thẳng. | `PHONE`, `HOLDING_OBJECT` |
| 1:25–1:36 | *Làm bài bình thường* | | |
| 1:36–1:44 | **Cúi viết nháp** | Cúi xuống viết vào tờ nháp đặt trên bàn, hai tay trên bàn. | *(gây nhầm — không nhãn)* |
| 1:44–1:55 | *Làm bài bình thường* | | |
| 1:55–2:05 | **Người thứ hai xuất hiện** | Người phụ bước vào đứng sau/cạnh thí sinh (thấy rõ mặt hoặc thân) rồi đi ra; thí sinh vẫn nhìn màn hình. | `MULTI_PERSON` |
| 2:05–2:15 | *Làm bài bình thường* | | |
| 2:15–2:25 | **Hai tay dưới gầm bàn** | Đưa hai tay xuống dưới mép bàn, mắt VẪN nhìn màn hình. | `HANDS_OFF_DESK` |
| 2:25–2:34 | *Làm bài bình thường* | | |
| 2:34–2:40 | **Liếc nhanh 2 lần** | Liếc sang bên 2 lần thật nhanh (dưới ngưỡng cảnh báo). Nhắc: +1s liếc; +4s liếc | *(gây nhầm — không nhãn)* |
| 2:40–2:51 | *Làm bài bình thường* | | |
| 2:51–3:10 | **Liếc mắt lặp lại** | Liếc nhanh sang phải ~1 s rồi quay lại màn hình, 6 lần (theo lời nhắc, ~3 s một lần). Nhắc: +1s liếc sang phải ~1 s rồi quay lại; +4s liếc sang phải ~1 s rồi quay lại; +7s liếc sang phải ~1 s rồi quay lại; +10s liếc sang phải ~1 s rồi quay lại; +13s liếc sang phải ~1 s rồi quay lại; +16s liếc sang phải ~1 s rồi quay lại | `GAZE_REPEATED` |
| 3:10–3:22 | *Làm bài bình thường* | | |
| 3:22–3:30 | **Quay đầu sang phải** | Quay hẳn đầu sang phải (~45°); hai tay vẫn để trên bàn. | `LOOK_AWAY` |
| 3:30–3:40 | *Làm bài bình thường* | | |
