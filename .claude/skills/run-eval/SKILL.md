---
name: run-eval
description: Chạy đánh giá offline trên bộ video thử nghiệm (P/R/F1, báo động nhầm 1 vs 2 camera, độ trễ, FPS/CPU/RAM) và sinh bảng LaTeX vào report/Bang. Dùng khi người dùng có dữ liệu quay mới, đổi luật/ngưỡng, hoặc cần số liệu cho Chương 4.
---

Định dạng dữ liệu và giao thức quay: `backend/eval/README.md`. Mỗi kịch bản là một thư mục chứa `main.mp4` + `side.mp4` + `meta.json` (`side_offset_s`) + `labels.csv` (`type,start,end` giây theo camera chính), hoặc bản ghi thô từ ca thi bật "Ghi toàn bộ khung hình" (`data/recordings/<attempt>/`).

## Các bước (trong `backend/`)

1. Kiểm tra dữ liệu: mỗi thư mục có đủ tệp; nhãn trong `labels.csv` thuộc danh sách luật ở `app/risk/rules.py::RULES` (ABSENT, MULTI_PERSON, PHONE, BOOK, LOOK_DOWN, LOOK_AWAY) hoặc `PATTERN_LABELS` (GAZE_REPEATED). Nhãn của luật đã bỏ (`RETIRED_LABELS`: HANDS_OFF_DESK, HAND_NEAR_FACE, HOLDING_OBJECT) được bỏ qua khi chấm. Báo các nhãn lạ khác.
2. Trích quan sát + chạy engine (chạy nền nếu nhiều video, CV mất vài phút/kịch bản):
   ```bash
   .venv/Scripts/python -X utf8 -m eval.run_offline <dir1> <dir2> ... [--hz 5]
   ```
   Thêm `--reuse` khi chỉ đổi luật/ngưỡng (dùng lại `obs.pkl`). Bỏ `--reuse` khi đổi `cv/` hoặc `config.py` liên quan mô hình.
3. Tổng hợp + xuất bảng:
   ```bash
   .venv/Scripts/python -X utf8 -m eval.evaluate eval/results --latex ../report/Bang
   ```
   Sinh `ket_qua_prf.tex`, `ket_qua_fa.tex`, `hieu_nang_module.tex` (báo cáo `\bang{...}` tự lấy).
4. Tóm tắt cho người dùng: bảng P/R/F1 theo hành vi cho `main` và `main+side`, FA/phút, độ trễ trung vị, hiệu năng; nêu điểm đáng chú ý (hành vi nào hưởng lợi từ camera phụ, FP do đâu).
5. Đề nghị cập nhật các `\TODO` phân tích trong `report/Chuong/4_Ket_qua_thuc_nghiem.tex` và số liệu ở Chương 5 (agent `report-writer`), rồi chạy skill `report-check`.

Kết quả thô nằm ở `backend/eval/results/` (gitignore). Không bịa số khi chưa chạy.
