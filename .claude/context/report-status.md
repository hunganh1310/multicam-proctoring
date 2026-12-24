# Trạng thái quyển đồ án (`report/`)

Mẫu SOICT (Overleaf), tiếng Việt, `DoAn.tex` là tệp chính; mỗi chương là một `subfiles` trong `report/Chuong/`. Đã viết đủ nội dung; đã biên dịch thử bằng TinyTeX trong thư mục tạm (23/12/2026: 103 trang, không lỗi, không thiếu `\ref`/`\cite`). Bản nộp vẫn biên dịch trên Overleaf bằng `report_overleaf.zip` (tạo lại bằng skill `report-check`).

## Cấu trúc chương

| Tệp | Nội dung |
|---|---|
| `0_2_Loi_cam_on`, `0_3/0_4_Tom_tat_*` | lời cảm ơn, tóm tắt Việt/Anh |
| `1_Gioi_thieu` | đặt vấn đề (thi chứng chỉ tại nhà), mục tiêu, phạm vi, bố cục |
| `2_Khao_sat` | khảo sát hệ thống + quy chế Pearson OnVUE/Kryterion/PSI (cấm nói vs cho phép đọc nhỏ), use case (có Hiệu chỉnh micro, Tạm dừng/tiếp tục, Tải .seb), yêu cầu phi chức năng (băng thông, SEB, BVDLCN) |
| `3_Cong_nghe` | YuNet/SFace, MediaPipe (tư thế đầu, blendshapes + mống mắt, `yaw_eff/pitch_eff`), YOLO, xử lý âm thanh (G.711 μ-law, dBFS, WebRTC VAD), NTP + lưới thời gian, Web Audio/AudioWorklet, SEB/Config Key, Vercel/AWS Local Zone/Caddy/Let's Encrypt |
| `4_Ket_qua_thuc_nghiem` | thiết kế (kiến trúc, gói, lớp, trình tự, ERD có cột mới — TikZ), xây dựng, kiểm thử (82 test, bảng 27 ca tách đôi `tab:kiem_thu`/`tab:kiem_thu_2`), **triển khai production (sơ đồ TikZ + bảng phương án loại)**, thực nghiệm (`tab:luoi_dong_bo`, `tab:dong_bo_mang`, `tab:hieu_nang_2`, `tab:chiu_tai`) |
| `5_Giai_phap_dong_gop` | 5.1 lưới thời gian + thích ứng 4 bậc; 5.2 risk engine (LOOK_DOWN/LOOK_AWAY/GAZE_REPEATED); 5.3 âm thanh kết hợp hình ảnh + tạm dừng (`section:5.am_thanh`); 5.4 SEB (`section:5.seb`); 5.5 lịch chạy (`section:5.3`); 5.6 đánh giá offline (`section:5.4`) |
| `6_Ket_luan` | kết luận, hạn chế (Config Key, VAD, ngưỡng chưa hiệu chỉnh, chưa đo mạng thật), hướng phát triển (điện thoại cắm USB, xử lý kết hợp tại client) |
| `Phu_luc_A/B` | đặc tả use case bổ sung (có Hiệu chỉnh micro, Tải .seb); hướng dẫn triển khai production + bảng biến môi trường + kịch bản quay dữ liệu mới |

Lưu ý: tên nhãn mục (`section:5.3`, `section:5.4`) giữ từ bản cũ nên không trùng số mục thực tế; `\ref` vẫn in đúng số.

## Macro riêng (trong `DoAn.tex`)

- `\TODO{...}` — chữ đỏ, đánh dấu chỗ thiếu số liệu. Đếm: `grep -c TODO report/Chuong/*.tex report/Bia*.tex`.
- `\hinh[width]{file}{caption}` — chèn `Hinhve/file`; nếu chưa có ảnh thì vẽ khung giữ chỗ.
- `\bang{file}` — `\input` từ `Bang/` (bảng sinh tự động bởi `eval.evaluate --latex`).

## Việc còn lại (cập nhật 25/12/2026)

> **Người dùng đang sửa trực tiếp trên Overleaf.** `report/` trong repo có thể cũ hơn: lấy bản mới nhất về trước khi sửa, không giao lại cả quyển.
> **Người dùng đã quyết định bỏ chỉ số P/R/F1:** mục 1 dưới đây không làm nữa, thay bằng gỡ bảng và `\TODO` chỉ số, thêm mục kiểm chứng 6 cảnh báo (`roadmap.md`, Đợt 5). Lỗi ở mục 5 đã sửa trong mã.

Còn 15 dòng `\TODO` trong chương/bìa, cộng các ô trống ở `Bang/ket_qua_prf.tex` và `ket_qua_fa.tex`. Tất cả đều cần dữ liệu hoặc thiết bị thật, không điền bằng ước lượng.

1. Quay 12 kịch bản thiết kế sẵn (`tab:bo_kich_ban`) → `eval.run_offline` + `eval.evaluate --latex ../report/Bang` → điền P/R/F1, báo nhầm, phân tích (Ch4, Ch5). Sau đó thay các câu có chú thích `% SAU KHI QUAY VIDEO…`, `% KHI CÓ SỐ LIỆU…` trong `0_2`, `0_3`, `0_4`, `4`, `6`.
2. Thiết bị thật: SEB (ca 15), micro (ca 20), Android/iOS qua Internet gia đình (ca 25).
3. Máy ảo AWS: cấu hình, chịu tải, chi phí mỗi ca (Ch4 mục Triển khai). Báo cáo hiện ghi rõ là *chưa* đưa lên AWS.
4. Học hàm/học vị GVHD trên `Bia.tex`, `Bia_lot.tex`.
5. Ca kiểm thử 11 ghi "Đạt một phần" vì lỗi điểm khi nộp bài (xem `roadmap.md`); sửa lỗi xong thì đổi thành "Đạt" và bỏ đoạn "Một lỗi còn tồn tại" (có chú thích hướng dẫn tại chỗ).

Đã xong: ảnh giao diện `Hinhve/ui_*.png` (chụp bằng camera giả lập, ảnh chân dung phạm vi công cộng); số đo hiệu năng, đồng bộ trên mạng giả lập, chịu tải trên laptop; đối chiếu `.bib` và quy chế Pearson/Kryterion/PSI.

## Quy ước viết

- Văn phong học thuật, ngôi "đồ án"/"em" (lời cảm ơn), không dùng "chúng tôi" lẫn lộn.
- Thuật ngữ tiếng Anh lần đầu: tiếng Việt (tiếng Anh, viết tắt) và thêm vào `Tu_viet_tat.tex`.
- Bảng: `table[H]` + `tabular` có `\hline` như mẫu; hình/bảng luôn có `\caption` + `\label{fig:...|tab:...}` và được nhắc đến bằng `\ref` trong văn bản.
- Trích dẫn `\cite{key}`; key phải tồn tại trong `.bib`.
- Số liệu trong văn bản phải khớp code (`rules.py`, `config.py`, `audio/monitor.py`, `cv/analyzer.py` hằng GAZE_*/MOUTH_*) — khi đổi code thì sửa báo cáo (bảng `tab:nguong`, `tab:bang_chung`, `tab:luat_am_thanh`, `tab:bac_chat_luong`).
- Dấu thập phân kiểu Việt trong văn bản (3,0~s), dấu chấm trong code.
