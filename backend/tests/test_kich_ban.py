"""Kịch bản quay dữ liệu phải luôn khớp với luật: nhãn hợp lệ, đoạn diễn đủ dài, đủ độ phủ."""
import json

import cv2
import numpy as np

from app.risk.rules import RETIRED_LABELS
from eval.dataset import load_scenario, read_labels
from eval.kich_ban import OUT_DIR, SCENARIOS, TAIL_S, validate, write_readme, write_scenario


def test_kich_ban_hop_le():
    # Đổi ngưỡng trong app/risk/rules.py mà đoạn diễn không còn đủ dài -> test này báo
    assert validate() == []


def test_nhan_da_sinh_khop_kich_ban_tru_luat_da_bo():
    """labels.csv đã commit (còn nhãn luật cũ) vẫn trùng mốc thời gian với kịch bản hiện tại."""
    for s in SCENARIOS:
        old = [(lb.type, lb.start, lb.end) for lb in read_labels(OUT_DIR / s.code / "labels.csv")]
        assert [x for x in old if x[0] not in RETIRED_LABELS] == s.labels(), s.code


def test_sinh_kich_ban_co_dong_tac_doi_chung(tmp_path):
    """Động tác hết nhãn (tay lên tai, cầm giấy...) vẫn sinh được kịch bản, ghi là không nhãn."""
    for s in SCENARIOS:
        write_scenario(s, tmp_path)
        assert not {lb.type for lb in read_labels(tmp_path / s.code / "labels.csv")} & set(RETIRED_LABELS)
    write_readme(tmp_path)
    row = next(ln for ln in (tmp_path / "s01" / "kich_ban.md").read_text(encoding="utf-8").splitlines() if "**Tay lên tai**" in ln)
    assert "không nhãn" in row


def test_meta_cu_con_desk_line_van_doc_duoc(tmp_path):
    (tmp_path / "main").mkdir()
    cv2.imwrite(str(tmp_path / "main" / "0.jpg"), np.zeros((48, 64, 3), np.uint8))
    (tmp_path / "main.csv").write_text("ts,file\n100.0,main/0.jpg\n", encoding="utf-8")
    (tmp_path / "meta.json").write_text(json.dumps({"desk_line": 0.62, "actor": "A"}), encoding="utf-8")
    (tmp_path / "labels.csv").write_text("type,start,end\nHANDS_OFF_DESK,1,5\n", encoding="utf-8")
    sc = load_scenario(tmp_path)
    assert sc.cameras == ["main"] and sc.meta["actor"] == "A" and len(sc.labels) == 1


def test_nhan_khong_chong_lan_giua_cac_dong_tac():
    for s in SCENARIOS:
        acts = [(st, en) for st, en, a in s.timeline if a is not None]
        for (_, e1), (s2, _) in zip(acts, acts[1:]):
            assert s2 - e1 >= 8, f"{s.code}: khoảng nghỉ {s2 - e1}s quá ngắn"
        assert s.timeline[-1][2] is None and s.timeline[-1][1] - s.timeline[-1][0] == TAIL_S
