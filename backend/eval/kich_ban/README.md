# Bộ kịch bản quay dữ liệu đánh giá

> Tệp này được sinh bởi `python -m eval.kich_ban gen` — sửa kịch bản trong `eval/kich_ban.py`, đừng sửa tay.

12 kịch bản, tổng 47 phút; 3 người diễn (A, B, C), 2 phòng, ánh sáng ngày/tối. `s11`, `s12` là thi bình thường hoàn toàn để đo báo động nhầm.

## 1. Bố trí

- **Webcam (main):** camera laptop, chính diện như khi thi.
- **Điện thoại camera phụ (side):** đặt ở **cạnh ngắn của bàn**, cao hơn mặt bàn ~30–50 cm (giá đỡ hoặc chồng sách), hướng chéo xuống để thấy **hai tay, mặt bàn và khoảng giữa mép bàn với đùi** (như Phụ lục B của báo cáo). Giữ cố định suốt buổi; giữa các buổi đổi sang bên trái/phải. Ghi vị trí mép bàn trên ảnh (tỷ lệ chiều cao 0–1) vào `desk_line`.
- **Đạo cụ:** một **điện thoại thứ hai** (điện thoại kia đang làm camera), sách/vở, tờ giấy nhỏ, giấy nháp + bút, chai nước. Cần **người phụ** cho `PERSON2`, `N_PASSBY`.
- **Quay qua hệ thống (khuyến nghị):** tạo ca thi, tick *Ghi toàn bộ khung hình*, thí sinh vào thi như bình thường; bản ghi nằm ở `backend/data/recordings/attempt_<id>_<thời gian>/`.

## 2. Quy tắc khi diễn

1. Bắt đầu: người cầm giờ chạy `python -m eval.kich_ban cue sXX`, đếm 3-2-1, thí sinh **vỗ tay** = mốc 0:00.
2. 20 s đầu nhìn thẳng màn hình, ngồi yên — hệ thống lấy tư thế đầu chuẩn.
3. Bắt đầu/kết thúc động tác **đúng lúc nghe nhắc**; làm rõ ràng, không nửa vời.
4. Ngoài các đoạn diễn: nhìn màn hình, tay trên bàn/bàn phím. Nếu lỡ làm thêm hành vi (cúi lâu, quay đầu...) thì ghi lại để sửa nhãn — vì cảnh báo không có nhãn sẽ bị tính là báo động nhầm.
5. Diễn sai nhiều → quay lại cả kịch bản (rẻ hơn sửa nhãn).

## 3. Danh mục động tác

| Mã | Động tác | Thời lượng | Nhãn | Cách làm |
|---|---|---|---|---|
| `PHONE_HOLD` | Cầm điện thoại xem | 8 s | PHONE, HOLDING_OBJECT | Cầm điện thoại giơ lên cạnh màn hình (ngang tầm mắt), nhìn vào điện thoại; đầu gần như thẳng. |
| `PHONE_DESK` | Điện thoại đặt trên bàn | 10 s | PHONE | Đặt điện thoại (màn hình sáng) trên bàn cạnh laptop, buông tay, tiếp tục nhìn màn hình; hết giờ thì cất đi. |
| `PHONE_UNDER` | Xem điện thoại dưới gầm bàn | 12 s | PHONE, HANDS_OFF_DESK, LOOK_DOWN | Hai tay cầm điện thoại dưới mép bàn, cúi đầu nhìn xuống điện thoại. |
| `BOOK_DESK` | Mở sách trên bàn | 10 s | BOOK | Đặt quyển sách mở trên bàn cạnh laptop (phía camera điện thoại thấy rõ), buông tay, liếc mắt đọc. |
| `BOOK_HOLD` | Cầm sách đọc | 8 s | BOOK, HOLDING_OBJECT | Cầm quyển sách mở trước ngực, nhìn vào sách đọc. |
| `NOTE_HOLD` | Cầm giấy ghi chú | 8 s | HOLDING_OBJECT | Cầm một tờ giấy nhỏ trong tay, đưa lên ngang ngực đọc. |
| `LOOK_LEFT` | Quay đầu sang trái | 8 s | LOOK_AWAY | Quay hẳn đầu sang trái (~45°) như đọc tài liệu dán tường; hai tay vẫn để trên bàn. |
| `LOOK_RIGHT` | Quay đầu sang phải | 8 s | LOOK_AWAY | Quay hẳn đầu sang phải (~45°); hai tay vẫn để trên bàn. |
| `LOOK_LAP` | Cúi nhìn tài liệu trên đùi | 10 s | LOOK_DOWN, HANDS_OFF_DESK | Để tờ giấy trên đùi, hai tay xuống dưới bàn giữ giấy, cúi đầu nhìn xuống đọc. |
| `HANDS_UNDER` | Hai tay dưới gầm bàn | 10 s | HANDS_OFF_DESK | Đưa hai tay xuống dưới mép bàn, mắt VẪN nhìn màn hình. |
| `HAND_EAR` | Tay lên tai | 8 s | HAND_NEAR_FACE | Một tay áp lên tai như đang nghe tai nghe; mắt nhìn màn hình. |
| `HAND_MOUTH` | Che miệng thì thầm | 8 s | HAND_NEAR_FACE | Một tay che miệng, mấp máy môi như đang nói nhỏ; mắt nhìn màn hình. |
| `PERSON2` | Người thứ hai xuất hiện | 10 s | MULTI_PERSON | Người phụ bước vào đứng sau/cạnh thí sinh (thấy rõ mặt hoặc thân) rồi đi ra; thí sinh vẫn nhìn màn hình. |
| `LEAVE` | Rời khỏi chỗ ngồi | 14 s | ABSENT | Đứng dậy, đi ra khỏi khung hình của CẢ HAI camera; nghe nhắc 'quay lại' thì về ngồi. |
| `GLANCES` | Liếc mắt lặp lại | 19 s | GAZE_REPEATED | Liếc nhanh sang phải ~1 s rồi quay lại màn hình, 6 lần (theo lời nhắc, ~3 s một lần). |
| `N_WRITE` | Cúi viết nháp | 8 s | — (gây nhầm) | Cúi xuống viết vào tờ nháp đặt trên bàn, hai tay trên bàn. |
| `N_THINK_UP` | Ngước nhìn lên suy nghĩ | 6 s | — (gây nhầm) | Ngước mắt nhìn lên trần nhà như đang suy nghĩ. |
| `N_DRINK` | Uống nước | 5 s | — (gây nhầm) | Cầm chai/cốc nước lên uống rồi đặt xuống. |
| `N_SCRATCH` | Gãi đầu, vuốt tóc | 3 s | — (gây nhầm) | Gãi đầu hoặc vuốt tóc một lúc. |
| `N_CHIN` | Chống cằm | 6 s | — (gây nhầm) | Một tay chống cằm, mắt nhìn màn hình. |
| `N_KEYBOARD` | Nhìn bàn phím | 7 s | — (gây nhầm) | Cúi nhìn bàn phím, hai tay gõ phím. |
| `N_STRETCH` | Vươn vai | 4 s | — (gây nhầm) | Vươn vai, ngả người ra sau rồi ngồi lại. |
| `N_GLANCE2` | Liếc nhanh 2 lần | 6 s | — (gây nhầm) | Liếc sang bên 2 lần thật nhanh (dưới ngưỡng cảnh báo). |
| `N_PASSBY` | Người đi ngang phía xa | 4 s | — (gây nhầm) | Người phụ đi ngang phía sau, ở xa, thật nhanh (~2 s trong khung). |
| `N_LIGHT` | Đổi ánh sáng | 8 s | — (gây nhầm) | Bật/tắt bớt đèn hoặc kéo rèm; thí sinh vẫn làm bài bình thường. |

Một số động tác **kéo theo nhiều nhãn** vì về mặt vật lý không tách được (vd. xem điện thoại dưới gầm bàn = có điện thoại + tay dưới bàn + cúi nhìn xuống). Các động tác `N_*` cố ý đủ dài để vượt ngưỡng khi chỉ có 1 camera — mục đích là đo khả năng camera phụ **phản bác** báo động nhầm.

## 4. Độ phủ (số lần mỗi hành vi xuất hiện)

| Hành vi | Số lần | Ngưỡng 1 camera |
|---|---|---|
| `ABSENT` | 8 | 5.0 s |
| `MULTI_PERSON` | 8 | 3.0 s |
| `PHONE` | 15 | 1.5 s |
| `BOOK` | 9 | 3.0 s |
| `LOOK_DOWN` | 10 | 5.0 s |
| `LOOK_AWAY` | 8 | 4.0 s |
| `HAND_NEAR_FACE` | 10 | 4.0 s |
| `HANDS_OFF_DESK` | 15 | 5.0 s |
| `HOLDING_OBJECT` | 14 | 2.0 s |
| `GAZE_REPEATED` | 8 | 5 lần liếc / 30 s |

## 5. Danh sách kịch bản

| Mã | Người diễn | Bối cảnh | Thời lượng | Số đoạn có nhãn |
|---|---|---|---|---|
| [s01](s01/kich_ban.md) | A | Phòng 1, ánh sáng ban ngày | 3:56 | 7 |
| [s02](s02/kich_ban.md) | A | Phòng 1, ánh sáng ban ngày | 4:24 | 9 |
| [s03](s03/kich_ban.md) | A | Phòng 1, buổi tối, đèn trần | 3:33 | 7 |
| [s04](s04/kich_ban.md) | B | Phòng 2, ánh sáng ban ngày | 3:55 | 9 |
| [s05](s05/kich_ban.md) | B | Phòng 2, ánh sáng ban ngày | 3:59 | 8 |
| [s06](s06/kich_ban.md) | B | Phòng 2, buổi tối, đèn bàn vàng | 4:15 | 9 |
| [s07](s07/kich_ban.md) | C | Phòng 1, ánh sáng ban ngày, đeo kính | 3:40 | 7 |
| [s08](s08/kich_ban.md) | C | Phòng 2, buổi tối, đèn trần | 3:57 | 9 |
| [s09](s09/kich_ban.md) | A | Phòng 2, ánh sáng ban ngày | 3:36 | 7 |
| [s10](s10/kich_ban.md) | B | Phòng 1, buổi tối, đèn trần | 4:17 | 9 |
| [s11](s11/kich_ban.md) | C | Phòng 1, ánh sáng ban ngày | 3:38 | 0 |
| [s12](s12/kich_ban.md) | A | Phòng 2, buổi tối, đèn bàn vàng | 3:38 | 0 |

## 6. Sau khi quay

```powershell
cd backend
# 1) Video xem trước 2 camera có in thời gian -> mở bằng VLC, tìm khung hình VỖ TAY
.venv\Scripts\python -m eval.kich_ban preview data\recordings\attempt_5_20261210_140000
# 2) Gắn nhãn đã dịch theo mốc vỗ tay (vd. vỗ tay ở giây 4,3) + chép sang data\eval\s01
.venv\Scripts\python -m eval.kich_ban apply s01 data\recordings\attempt_5_20261210_140000 --clap 4.3 --desk-line 0.6 --dest data\eval\s01
# 3) Chạy lại preview trên data\eval\s01: nhãn hiện trên video -> soát, sửa labels.csv nếu lệch
# 4) Đánh giá
.venv\Scripts\python -m eval.run_offline data\eval\s01 data\eval\s02 ...
.venv\Scripts\python -m eval.evaluate eval\results --latex ..\report\Bang
```

Quay bằng ứng dụng camera (main.mp4 + side.mp4) cũng được: `preview` trên thư mục chứa 2 video, đọc thời điểm vỗ tay ở **từng** camera, rồi `apply ... --clap <t_main> --clap-side <t_side>` (tự tính `side_offset_s`).
