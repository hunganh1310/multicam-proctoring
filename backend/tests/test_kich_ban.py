"""Kịch bản quay dữ liệu phải luôn khớp với luật: nhãn hợp lệ, đoạn diễn đủ dài, đủ độ phủ."""
from eval.kich_ban import SCENARIOS, TAIL_S, validate


def test_kich_ban_hop_le():
    # Đổi ngưỡng trong app/risk/rules.py mà đoạn diễn không còn đủ dài -> test này báo
    assert validate() == []


def test_nhan_khong_chong_lan_giua_cac_dong_tac():
    for s in SCENARIOS:
        acts = [(st, en) for st, en, a in s.timeline if a is not None]
        for (_, e1), (s2, _) in zip(acts, acts[1:]):
            assert s2 - e1 >= 8, f"{s.code}: khoảng nghỉ {s2 - e1}s quá ngắn"
        assert s.timeline[-1][2] is None and s.timeline[-1][1] - s.timeline[-1][0] == TAIL_S
