---
name: report-check
description: Kiểm tra tĩnh quyển đồ án LaTeX (ngoặc, môi trường, \ref, \cite, số \TODO) và đóng gói report_overleaf.zip để biên dịch trên Overleaf. Dùng sau mỗi lần sửa report/ hoặc khi người dùng cần tải báo cáo lên Overleaf.
---

Máy này không có TeX nên không biên dịch được cục bộ. Kiểm tra tĩnh rồi đóng gói cho Overleaf.

Chạy từ gốc repo:

```bash
backend/.venv/Scripts/python .claude/skills/report-check/texcheck.py report
backend/.venv/Scripts/python .claude/skills/report-check/make_overleaf_zip.py report report_overleaf.zip
```

1. `texcheck.py` in ra: lệch ngoặc / `\end` không khớp theo tệp, `\ref` thiếu `\label`, `\cite` thiếu khóa bib, khóa bib không dùng (chỉ để tham khảo), số `\TODO` theo tệp, và dòng cuối `OK` hoặc `CÓ LỖI`. Sửa hết lỗi trước khi đóng gói.
2. `make_overleaf_zip.py` tạo zip với đường dẫn `/` (zip tạo bằng PowerShell `Compress-Archive` dùng `\` và Overleaf giải nén sai thư mục — đừng dùng).
3. Báo người dùng: kết quả kiểm tra, số `\TODO` còn lại, đường dẫn zip. Nhắc rằng lỗi biên dịch thật (gói thiếu, lỗi TikZ) chỉ thấy trên Overleaf — nếu họ gửi log, đọc và sửa.

Lỗi hay gặp trên Overleaf: biến `\foreach` trùng lệnh LaTeX; `_`/`%`/`&`/`#` chưa escape trong văn bản (trong `\texttt` cũng phải escape); ảnh trong `\hinh` có tên sai phần mở rộng; `algorithm2e` dùng `\;` cuối dòng.
