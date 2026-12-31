# Trạng thái quyển đồ án (`report/`)

Mẫu SOICT (Overleaf), tiếng Việt, `DoAn.tex` là tệp chính; mỗi chương là một `subfiles` trong `report/Chuong/`. Đã viết đủ nội dung; đã biên dịch thử bằng TinyTeX trong thư mục tạm (29/12/2026: 110 trang, không lỗi, không có `??`, không dòng nào tràn lề quá 4 pt). Bản nộp vẫn biên dịch trên Overleaf bằng `report_overleaf.zip` (tạo lại bằng skill `report-check`).

## Cấu trúc chương

| Tệp | Nội dung |
|---|---|
| `0_2_Loi_cam_on`, `0_3/0_4_Tom_tat_*` | lời cảm ơn, tóm tắt Việt/Anh |
| `1_Gioi_thieu` | đặt vấn đề (thi chứng chỉ tại nhà), mục tiêu, phạm vi, bố cục |
| `2_Khao_sat` | khảo sát hệ thống + quy chế Pearson OnVUE/Kryterion/PSI (cấm nói vs cho phép đọc nhỏ), use case (có Hiệu chỉnh micro, Tạm dừng/tiếp tục, Tải .seb), yêu cầu phi chức năng (băng thông, SEB, BVDLCN) |
| `3_Cong_nghe` | YuNet/SFace, MediaPipe (tư thế đầu, blendshapes + mống mắt, `yaw_eff/pitch_eff`), YOLO, xử lý âm thanh (G.711 μ-law, dBFS, WebRTC VAD), NTP + lưới thời gian, Web Audio/AudioWorklet, SEB/Config Key, Vercel/AWS Local Zone/Caddy/Let's Encrypt |
| `4_Ket_qua_thuc_nghiem` | thiết kế (kiến trúc, gói, lớp, trình tự, ERD có cột mới — TikZ), xây dựng, kiểm thử (208 test, 36 ca trong `tab:kiem_thu`, `tab:kiem_thu_2`, `tab:kiem_thu_3`), **triển khai production (sơ đồ TikZ + bảng phương án loại)**, thực nghiệm (`tab:canh_bao_kich_ban`, `tab:mot_hai_camera`, `tab:luoi_dong_bo`, `tab:dong_bo_mang`, `tab:mang_yeu`, `tab:hieu_nang_2`, `tab:chiu_tai`); không có P/R/F1 |
| `5_Giai_phap_dong_gop` | 5.1 lưới thời gian, `ack`, thích ứng 4 bậc, ghép khung khi một camera trễ; 5.2 risk engine (8 luật, có FACE_HIDDEN/SIDE_NO_VIEW, khoảng trống quan sát, GAZE_REPEATED); 5.3 âm thanh kết hợp hình ảnh + tạm dừng (`section:5.am_thanh`); 5.4 SEB (`section:5.seb`); 5.5 lịch chạy (`section:5.3`); 5.6 đánh giá offline (`section:5.4`) |
| `6_Ket_luan` | kết luận, hạn chế (Config Key, VAD, ngưỡng chưa hiệu chỉnh, chưa đo mạng thật và người thật), hướng phát triển (điện thoại cắm USB, xử lý kết hợp tại client) |
| `Phu_luc_A/B` | đặc tả use case bổ sung (có Hiệu chỉnh micro, Tải .seb); hướng dẫn triển khai production + bảng biến môi trường + kịch bản quay dữ liệu mới |

Lưu ý: tên nhãn mục (`section:5.3`, `section:5.4`) giữ từ bản cũ nên không trùng số mục thực tế; `\ref` vẫn in đúng số.

## Macro riêng (trong `DoAn.tex`)

- `\TODO{...}` — chữ đỏ, đánh dấu chỗ thiếu số liệu. Đếm: `grep -c TODO report/Chuong/*.tex report/Bia*.tex`.
- `\hinh[width]{file}{caption}` — chèn `Hinhve/file`; nếu chưa có ảnh thì vẽ khung giữ chỗ.
- `\bang{file}` — `\input` từ `Bang/` (bảng sinh tự động bởi `eval.evaluate --latex`).

## Việc còn lại (cập nhật 29/12/2026)

> Từ 29/12/2026 sửa thẳng `report/` trong repo, **không cần đồng bộ với Overleaf trước** (người dùng quyết định). Overleaf chỉ dùng để biên dịch bản nộp.
> Người dùng đã bỏ chỉ số P/R/F1 (25/12/2026): đã gỡ khỏi báo cáo. `Bang/ket_qua_prf.tex` và `Bang/ket_qua_fa.tex` không còn được nhúng.

Còn 9 `\TODO`, đều cần thiết bị hoặc thông tin thật, không điền bằng ước lượng:

1. SEB thật trên Windows/macOS: ca 15 (Ch4) và mục 5.4.
2. Micro thật (đọc nhỏ, người khác nhắc bài): ca 20, mục 4.6.2 và mục 5.3.
3. Android/iOS qua Internet gia đình: ca 25, độ lệch đồng bộ và băng thông ở mục 4.6.3.
4. Máy ảo AWS: loại máy, vCPU, RAM, chịu tải trên máy đó, chi phí mỗi ca (mục 4.5.2).
5. Học hàm/học vị GVHD trên `Bia.tex` (`Bia_lot.tex` đang ghi "TS.").

Số liệu trong Ch4 đo trên laptop Ryzen 7 5800H với thí sinh giả lập và ảnh tĩnh. Ảnh `Hinhve/ui_*.png` chụp bằng camera giả lập, chân dung thuộc phạm vi công cộng.

## Quy ước viết

- Văn phong học thuật, ngôi "đồ án"/"em" (lời cảm ơn), không dùng "chúng tôi" lẫn lộn.
- Thuật ngữ tiếng Anh lần đầu: tiếng Việt (tiếng Anh, viết tắt) và thêm vào `Tu_viet_tat.tex`.
- Bảng: `table[H]` + `tabular` có `\hline` như mẫu; hình/bảng luôn có `\caption` + `\label{fig:...|tab:...}` và được nhắc đến bằng `\ref` trong văn bản.
- Trích dẫn `\cite{key}`; key phải tồn tại trong `.bib`.
- Số liệu trong văn bản phải khớp code (`rules.py`, `config.py`, `audio/monitor.py`, `cv/analyzer.py` hằng GAZE_*/MOUTH_*) — khi đổi code thì sửa báo cáo (bảng `tab:nguong`, `tab:bang_chung`, `tab:luat_am_thanh`, `tab:bac_chat_luong`).
- Dấu thập phân kiểu Việt trong văn bản (3,0~s), dấu chấm trong code.
