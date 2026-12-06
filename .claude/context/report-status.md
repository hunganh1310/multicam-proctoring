# Trạng thái quyển đồ án (`report/`)

Mẫu SOICT (Overleaf), tiếng Việt, `DoAn.tex` là tệp chính; mỗi chương là một `subfiles` trong `report/Chuong/`. Đã viết đủ nội dung; chưa biên dịch cục bộ (máy không có TeX) — người dùng biên dịch trên Overleaf bằng `report_overleaf.zip` (tạo lại bằng skill `report-check`).

## Cấu trúc chương

| Tệp | Nội dung |
|---|---|
| `0_2_Loi_cam_on`, `0_3/0_4_Tom_tat_*` | lời cảm ơn, tóm tắt Việt/Anh |
| `1_Gioi_thieu` | đặt vấn đề (thi chứng chỉ tại nhà), mục tiêu, phạm vi, bố cục |
| `2_Khao_sat` | khảo sát hệ thống + quy chế Pearson OnVUE/Kryterion/PSI (cấm nói vs cho phép đọc nhỏ), use case (có Hiệu chỉnh micro, Tạm dừng/tiếp tục, Tải .seb), yêu cầu phi chức năng (băng thông, SEB, BVDLCN) |
| `3_Cong_nghe` | YuNet/SFace, MediaPipe (tư thế đầu, blendshapes + mống mắt, `yaw_eff/pitch_eff`), YOLO, xử lý âm thanh (G.711 μ-law, dBFS, WebRTC VAD), NTP + lưới thời gian, Web Audio/AudioWorklet, SEB/Config Key, Vercel/AWS Local Zone/Caddy/Let's Encrypt |
| `4_Ket_qua_thuc_nghiem` | thiết kế (kiến trúc, gói, lớp, trình tự, ERD có cột mới — TikZ), xây dựng, kiểm thử (72 test, bảng 25 ca), **triển khai production (sơ đồ TikZ + bảng phương án loại)**, thực nghiệm (bảng lưới đồng bộ `tab:luoi_dong_bo`) |
| `5_Giai_phap_dong_gop` | 5.1 lưới thời gian + thích ứng 4 bậc; 5.2 risk engine (LOOK_DOWN/LOOK_AWAY/GAZE_REPEATED); 5.3 âm thanh kết hợp hình ảnh + tạm dừng (`section:5.am_thanh`); 5.4 SEB (`section:5.seb`); 5.5 lịch chạy (`section:5.3`); 5.6 đánh giá offline (`section:5.4`) |
| `6_Ket_luan` | kết luận, hạn chế (Config Key, VAD, ngưỡng chưa hiệu chỉnh, chưa đo mạng thật), hướng phát triển (điện thoại cắm USB, xử lý kết hợp tại client) |
| `Phu_luc_A/B` | đặc tả use case bổ sung (có Hiệu chỉnh micro, Tải .seb); hướng dẫn triển khai production + bảng biến môi trường + kịch bản quay dữ liệu mới |

Lưu ý: tên nhãn mục (`section:5.3`, `section:5.4`) giữ từ bản cũ nên không trùng số mục thực tế; `\ref` vẫn in đúng số.

## Macro riêng (trong `DoAn.tex`)

- `\TODO{...}` — chữ đỏ, đánh dấu chỗ thiếu số liệu. Đếm: `grep -c TODO report/Chuong/*.tex report/Bia*.tex`.
- `\hinh[width]{file}{caption}` — chèn `Hinhve/file`; nếu chưa có ảnh thì vẽ khung giữ chỗ.
- `\bang{file}` — `\input` từ `Bang/` (bảng sinh tự động bởi `eval.evaluate --latex`).

## Việc còn lại (36 `\TODO`, cập nhật 06/12/2026 sau Đợt 2–3)

1. Số liệu thực nghiệm Chương 4/5 (bảng dataset, P/R/F1 — bảng sinh lại sẽ có thêm LOOK_DOWN, GAZE_REPEATED —, FA/phút, hiệu năng ảnh 512 px, phân tích) — cần bộ video thật → `eval.run_offline` + `eval.evaluate --latex ../report/Bang`.
2. Đo trên thiết bị thật qua Internet gia đình: độ lệch đồng bộ, mốc bị bỏ, băng thông thực (Ch4 `tab:luoi_dong_bo` hiện chỉ có số E2E giả lập cùng máy); so sánh với cách cũ.
3. Âm thanh với micro thật: mức noise/speech, đọc nhỏ có bị cảnh báo, OTHER_VOICE, tạm dừng nhầm (Ch4 mục đánh giá, Ch5 mục âm thanh).
4. SEB thật trên Windows/macOS (ca kiểm thử 15), micro thật (ca 20), Android/iOS thật (ca 25), ca 9–11.
5. Triển khai: thông số máy ảo thật, đo chịu tải N thí sinh, chi phí mỗi ca (Ch4 mục Triển khai).
6. Ảnh giao diện `report/Hinhve/ui_precheck.png`, `ui_audio.png` (mới), `ui_phone.png`, `ui_monitor.png`, `ui_attempt.png`.
7. Học hàm/học vị GVHD trên `Bia.tex`, `Bia_lot.tex`; cá nhân hóa lời cảm ơn.
8. Đối chiếu `Danh_sach_tai_lieu_tham_khao.bib` với nguồn gốc (viết từ trí nhớ). Các mục thêm Đợt 2–3 (khối có chú thích "CẦN ĐỐI CHIẾU") đặc biệt cần kiểm tra URL: `pearsononvue`, `kryterion`, `psi`, `seb`, `sebconfigkey`, `luatbvdlcn2025`, `mpfacelandmarker`, `webaudio`, `g711`, `webrtcvad`, `caddy`, `rfc8555`, `vercel`, `awslocalzones`; nội dung quy chế âm thanh của Kryterion/Pearson/PSI ở Ch2 mục 2.1 cần đối chiếu với trang hỗ trợ hiện hành.

## Quy ước viết

- Văn phong học thuật, ngôi "đồ án"/"em" (lời cảm ơn), không dùng "chúng tôi" lẫn lộn.
- Thuật ngữ tiếng Anh lần đầu: tiếng Việt (tiếng Anh, viết tắt) và thêm vào `Tu_viet_tat.tex`.
- Bảng: `table[H]` + `tabular` có `\hline` như mẫu; hình/bảng luôn có `\caption` + `\label{fig:...|tab:...}` và được nhắc đến bằng `\ref` trong văn bản.
- Trích dẫn `\cite{key}`; key phải tồn tại trong `.bib`.
- Số liệu trong văn bản phải khớp code (`rules.py`, `config.py`, `audio/monitor.py`, `cv/analyzer.py` hằng GAZE_*/MOUTH_*) — khi đổi code thì sửa báo cáo (bảng `tab:nguong`, `tab:bang_chung`, `tab:luat_am_thanh`, `tab:bac_chat_luong`).
- Dấu thập phân kiểu Việt trong văn bản (3,0~s), dấu chấm trong code.
