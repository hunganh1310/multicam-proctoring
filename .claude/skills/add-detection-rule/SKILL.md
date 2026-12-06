---
name: add-detection-rule
description: Thêm một hành vi gian lận mới (hoặc sự kiện tức thời) vào toàn bộ hệ thống — đặc trưng CV, luật đa camera, test, nhãn giao diện, đánh giá và báo cáo. Dùng khi người dùng muốn phát hiện thêm hành vi (ví dụ: đeo tai nghe, nhìn màn hình thứ hai, nói chuyện).
---

Thay đổi một hành vi chạm tới nhiều tầng. Làm đủ checklist dưới đây; đọc `.claude/context/architecture.md` nếu cần.

## Luật theo thời gian (qua RiskEngine)

1. **Đặc trưng** — `backend/app/cv/analyzer.py::derive_features`: thêm khóa `f["..."]` tính từ `CameraObservation` (faces/pose/hands/objects). Trả `None` khi không quan sát được. Nếu cần mô hình/lớp YOLO mới: thêm id lớp ở `cv/objects.py`, mô hình mới thì theo mục "Mô hình CV mới" trong architecture.md.
2. **Hàm bằng chứng** — `backend/app/risk/rules.py`: viết `ev_<ten>(obs, ctx) -> Evidence` trả `{cam: True|False|None}` cho các camera `_avail`. `False` chỉ khi camera *thấy* bằng chứng phản bác.
3. **Luật** — thêm `Rule("TYPE", "Nhãn tiếng Việt", severity, t_single, t_multi, t_contested, ev_fn, primary=?, gap=?)` vào `RULES`. Gợi ý: `t_multi ≈ t_single/2`; `t_contested=None` nếu camera phản bác thì bỏ qua hẳn.
4. **Test** — `backend/tests/test_risk_engine.py`: ca 2 camera xác nhận (cảnh báo nhanh, `confirmed_multi_view`), 1 camera (chậm hơn), bị phản bác (không cảnh báo hoặc rất chậm), ngắt quãng < `gap` không tách sự kiện.
5. **Giao diện** — `frontend/src/lib/api.ts::EVENT_LABELS` thêm `TYPE: 'nhãn ngắn'`; `npm run build`.
6. **Đánh giá** — `eval.evaluate` tự lấy từ `RULES`; cập nhật bảng kịch bản quay trong `backend/eval/README.md`.
7. **Báo cáo** — bảng luật trong `report/Chuong/5_Giai_phap_dong_gop.tex`, bảng kịch bản `report/Chuong/Phu_luc_B.tex` (`tab:kich_ban`), danh sách chức năng ở Chương 2 nếu cần; chạy skill `report-check`.

## Sự kiện tức thời (không qua máy trạng thái)

Thêm vào `INSTANT_LABELS` trong `rules.py`, phát bằng `engine.instant(TYPE, ts, details)` từ nơi phát hiện (ví dụ `routers/candidate.py::browser-event` cho sự kiện trình duyệt), thêm nhãn frontend và test.

## Kiểm chứng

`.venv/Scripts/python -m pytest -q` → chạy server + `simulate_client.py` với video có hành vi (skill `dev-server`) → thấy cảnh báo trên `/monitor` kèm ảnh/clip. Báo rõ phần nào chưa kiểm được trên dữ liệu thật.
