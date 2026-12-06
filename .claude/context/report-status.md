# Trạng thái quyển đồ án (`report/`)

Mẫu SOICT (Overleaf), tiếng Việt, `DoAn.tex` là tệp chính; mỗi chương là một `subfiles` trong `report/Chuong/`. Đã viết đủ nội dung; chưa biên dịch cục bộ (máy không có TeX) — người dùng biên dịch trên Overleaf bằng `report_overleaf.zip` (tạo lại bằng skill `report-check`).

## Cấu trúc chương

| Tệp | Nội dung |
|---|---|
| `0_2_Loi_cam_on`, `0_3/0_4_Tom_tat_*` | lời cảm ơn, tóm tắt Việt/Anh |
| `1_Gioi_thieu` | đặt vấn đề, mục tiêu, phạm vi, bố cục |
| `2_Khao_sat` | khảo sát hệ thống thương mại/nghiên cứu, use case, yêu cầu chức năng/phi chức năng |
| `3_Cong_nghe` | YuNet/SFace, MediaPipe, YOLO, FastAPI, WebSocket, React, SQLite, Docker |
| `4_Ket_qua_thuc_nghiem` | thiết kế (kiến trúc, gói, lớp, trình tự, ERD — TikZ), xây dựng, kiểm thử, **thực nghiệm** |
| `5_Giai_phap_dong_gop` | đồng bộ đa luồng, kết hợp đa góc nhìn + bảng luật, bằng chứng, đánh giá tự động |
| `6_Ket_luan` | kết luận, hạn chế, hướng phát triển |
| `Phu_luc_A/B` | đặc tả use case bổ sung; hướng dẫn cài đặt + quay dữ liệu |

## Macro riêng (trong `DoAn.tex`)

- `\TODO{...}` — chữ đỏ, đánh dấu chỗ thiếu số liệu. Đếm: `grep -c TODO report/Chuong/*.tex report/Bia*.tex`.
- `\hinh[width]{file}{caption}` — chèn `Hinhve/file`; nếu chưa có ảnh thì vẽ khung giữ chỗ.
- `\bang{file}` — `\input` từ `Bang/` (bảng sinh tự động bởi `eval.evaluate --latex`).

## Việc còn lại (34 `\TODO`)

1. Số liệu thực nghiệm Chương 4/5 (bảng dataset, P/R/F1, FA/phút, hiệu năng trực tuyến, phân tích) — cần bộ video thật → `eval.run_offline` + `eval.evaluate --latex ../report/Bang`.
2. Ảnh giao diện `report/Hinhve/ui_precheck.png`, `ui_phone.png`, `ui_monitor.png`, `ui_attempt.png`.
3. Ca kiểm thử 9–11 (ngắt điện thoại, tải lại trang, hết giờ) — cột kết quả.
4. Học hàm/học vị GVHD trên `Bia.tex`, `Bia_lot.tex`; cá nhân hóa lời cảm ơn.
5. Đối chiếu `Danh_sach_tai_lieu_tham_khao.bib` với nguồn gốc (viết từ trí nhớ).

## Quy ước viết

- Văn phong học thuật, ngôi "đồ án"/"em" (lời cảm ơn), không dùng "chúng tôi" lẫn lộn.
- Thuật ngữ tiếng Anh lần đầu: tiếng Việt (tiếng Anh, viết tắt) và thêm vào `Tu_viet_tat.tex`.
- Bảng: `table[H]` + `tabular` có `\hline` như mẫu; hình/bảng luôn có `\caption` + `\label{fig:...|tab:...}` và được nhắc đến bằng `\ref` trong văn bản.
- Trích dẫn `\cite{key}`; key phải tồn tại trong `.bib`.
- Số liệu trong văn bản phải khớp code (`rules.py`, `config.py`) — khi đổi code thì sửa báo cáo.
- Dấu thập phân kiểu Việt trong văn bản (3,0~s), dấu chấm trong code.
