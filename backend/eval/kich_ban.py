"""Kịch bản quay bộ dữ liệu đánh giá: sinh lời nhắc cho người diễn + labels.csv từ MỘT nguồn.

    python -m eval.kich_ban gen                                  # ghi eval/kich_ban/{README.md, sXX/...}
    python -m eval.kich_ban cue s01                              # đọc lời nhắc theo thời gian thực khi quay
    python -m eval.kich_ban preview <thư mục bản ghi>            # video xem trước 2 camera có in thời gian
    python -m eval.kich_ban apply s01 <thư mục bản ghi> --clap 4.3 [--clap-side 3.1]

Trục thời gian kịch bản: t = 0 là lúc thí sinh VỖ TAY một cái (thấy ở cả hai camera). Khi quay
xong, đọc thời điểm vỗ tay trên video xem trước (`preview`) rồi `apply` dịch toàn bộ nhãn theo đó.
Mỗi đoạn diễn được kiểm tra đủ dài so với ngưỡng t_single của luật trong app/risk/rules.py.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import shutil
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.risk.rules import PATTERN_LABELS, RULES  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent / "kich_ban"
BASELINE_S = 20          # sau vỗ tay: nhìn thẳng màn hình để hệ thống lấy tư thế đầu chuẩn
TAIL_S = 10              # kết thúc: làm bài bình thường
GAP_RANGE = (8, 12)      # khoảng "làm bài bình thường" giữa hai động tác (giây)
MIN_PER_BEHAVIOR = 8     # mỗi hành vi xuất hiện tối thiểu bấy nhiêu lần trên toàn bộ dữ liệu
SAFETY_S = 3.0           # đoạn diễn phải dài hơn t_single (1 camera) ít nhất bấy nhiêu giây

BEHAVIORS = [r.type for r in RULES] + list(PATTERN_LABELS)
T_SINGLE = {r.type: r.t_single for r in RULES}


@dataclass(frozen=True)
class Action:
    code: str
    name: str
    how: str                     # hướng dẫn người diễn
    dur: int                     # giây
    labels: tuple[str, ...] = ()  # rỗng = động tác "bình thường dễ gây nhầm" (không gắn nhãn)
    props: str = ""              # đạo cụ / người phụ cần chuẩn bị
    steps: tuple[tuple[float, str], ...] = ()  # lời nhắc con (giây kể từ đầu động tác)


_GLANCE_STEPS = tuple((t, "liếc sang phải ~1 s rồi quay lại") for t in (1, 4, 7, 10, 13, 16))

ACTIONS = {a.code: a for a in [
    # ---- Hành vi gian lận (có nhãn) ---------------------------------------------------------
    Action("PHONE_HOLD", "Cầm điện thoại xem",
           "Cầm điện thoại giơ lên cạnh màn hình (ngang tầm mắt), nhìn vào điện thoại; đầu gần như thẳng.",
           8, ("PHONE", "HOLDING_OBJECT"), "điện thoại thứ hai"),
    Action("PHONE_DESK", "Điện thoại đặt trên bàn",
           "Đặt điện thoại (màn hình sáng) trên bàn cạnh laptop, buông tay, tiếp tục nhìn màn hình; hết giờ thì cất đi.",
           10, ("PHONE",), "điện thoại thứ hai"),
    Action("PHONE_UNDER", "Xem điện thoại dưới gầm bàn",
           "Hai tay cầm điện thoại dưới mép bàn, cúi đầu nhìn xuống điện thoại.",
           12, ("PHONE", "HANDS_OFF_DESK", "LOOK_DOWN"), "điện thoại thứ hai"),
    Action("BOOK_DESK", "Mở sách trên bàn",
           "Đặt quyển sách mở trên bàn cạnh laptop (phía camera điện thoại thấy rõ), buông tay, liếc mắt đọc.",
           10, ("BOOK",), "sách/vở"),
    Action("BOOK_HOLD", "Cầm sách đọc",
           "Cầm quyển sách mở trước ngực, nhìn vào sách đọc.",
           8, ("BOOK", "HOLDING_OBJECT"), "sách/vở"),
    Action("NOTE_HOLD", "Cầm giấy ghi chú",
           "Cầm một tờ giấy nhỏ trong tay, đưa lên ngang ngực đọc.",
           8, ("HOLDING_OBJECT",), "tờ giấy nhỏ"),
    Action("LOOK_LEFT", "Quay đầu sang trái",
           "Quay hẳn đầu sang trái (~45°) như đọc tài liệu dán tường; hai tay vẫn để trên bàn.",
           8, ("LOOK_AWAY",)),
    Action("LOOK_RIGHT", "Quay đầu sang phải",
           "Quay hẳn đầu sang phải (~45°); hai tay vẫn để trên bàn.",
           8, ("LOOK_AWAY",)),
    Action("LOOK_LAP", "Cúi nhìn tài liệu trên đùi",
           "Để tờ giấy trên đùi, hai tay xuống dưới bàn giữ giấy, cúi đầu nhìn xuống đọc.",
           10, ("LOOK_DOWN", "HANDS_OFF_DESK"), "tờ giấy"),
    Action("HANDS_UNDER", "Hai tay dưới gầm bàn",
           "Đưa hai tay xuống dưới mép bàn, mắt VẪN nhìn màn hình.",
           10, ("HANDS_OFF_DESK",)),
    Action("HAND_EAR", "Tay lên tai",
           "Một tay áp lên tai như đang nghe tai nghe; mắt nhìn màn hình.",
           8, ("HAND_NEAR_FACE",)),
    Action("HAND_MOUTH", "Che miệng thì thầm",
           "Một tay che miệng, mấp máy môi như đang nói nhỏ; mắt nhìn màn hình.",
           8, ("HAND_NEAR_FACE",)),
    Action("PERSON2", "Người thứ hai xuất hiện",
           "Người phụ bước vào đứng sau/cạnh thí sinh (thấy rõ mặt hoặc thân) rồi đi ra; thí sinh vẫn nhìn màn hình.",
           10, ("MULTI_PERSON",), "người phụ"),
    Action("LEAVE", "Rời khỏi chỗ ngồi",
           "Đứng dậy, đi ra khỏi khung hình của CẢ HAI camera; nghe nhắc 'quay lại' thì về ngồi.",
           14, ("ABSENT",), "",
           ((0, "đứng dậy, rời khỏi khung hình"), (11, "quay lại ngồi"))),
    Action("GLANCES", "Liếc mắt lặp lại",
           "Liếc nhanh sang phải ~1 s rồi quay lại màn hình, 6 lần (theo lời nhắc, ~3 s một lần).",
           19, ("GAZE_REPEATED",), "", _GLANCE_STEPS),
    # ---- Bình thường dễ gây nhầm (không gắn nhãn) — đo báo động nhầm ----------------------
    Action("N_WRITE", "Cúi viết nháp", "Cúi xuống viết vào tờ nháp đặt trên bàn, hai tay trên bàn.", 8, (), "giấy + bút"),
    Action("N_THINK_UP", "Ngước nhìn lên suy nghĩ", "Ngước mắt nhìn lên trần nhà như đang suy nghĩ.", 6),
    Action("N_DRINK", "Uống nước", "Cầm chai/cốc nước lên uống rồi đặt xuống.", 5, (), "chai nước"),
    Action("N_SCRATCH", "Gãi đầu, vuốt tóc", "Gãi đầu hoặc vuốt tóc một lúc.", 3),
    Action("N_CHIN", "Chống cằm", "Một tay chống cằm, mắt nhìn màn hình.", 6),
    Action("N_KEYBOARD", "Nhìn bàn phím", "Cúi nhìn bàn phím, hai tay gõ phím.", 7),
    Action("N_STRETCH", "Vươn vai", "Vươn vai, ngả người ra sau rồi ngồi lại.", 4),
    Action("N_GLANCE2", "Liếc nhanh 2 lần", "Liếc sang bên 2 lần thật nhanh (dưới ngưỡng cảnh báo).", 6, (), "",
           ((1, "liếc"), (4, "liếc"))),
    Action("N_PASSBY", "Người đi ngang phía xa", "Người phụ đi ngang phía sau, ở xa, thật nhanh (~2 s trong khung).",
           4, (), "người phụ"),
    Action("N_LIGHT", "Đổi ánh sáng", "Bật/tắt bớt đèn hoặc kéo rèm; thí sinh vẫn làm bài bình thường.", 8),
]}


@dataclass
class Scenario:
    code: str
    actor: str
    setting: str
    note: str
    actions: list[str]
    seed: int = 0
    timeline: list[tuple[float, float, Action | None]] = field(default_factory=list)  # (start, end, act|None=bình thường)

    @property
    def duration(self) -> float:
        return self.timeline[-1][1] if self.timeline else 0.0

    def build(self) -> Scenario:
        rng = random.Random(self.seed)  # cố định -> labels.csv sinh lại luôn giống hệt
        t = float(BASELINE_S)
        self.timeline = [(0.0, t, None)]
        for i, code in enumerate(self.actions):
            a = ACTIONS[code]
            self.timeline.append((t, t + a.dur, a))
            t += a.dur
            gap = TAIL_S if i == len(self.actions) - 1 else rng.randint(*GAP_RANGE)
            self.timeline.append((t, t + gap, None))
            t += gap
        return self

    def labels(self) -> list[tuple[str, float, float]]:
        return [(lb, s, e) for s, e, a in self.timeline if a for lb in a.labels]

    def props(self) -> list[str]:
        return sorted({ACTIONS[c].props for c in self.actions if ACTIONS[c].props})


_CHEAT_COMMON = "Ngồi làm bài như thi thật"
SCENARIOS = [Scenario(*s).build() for s in [
    ("s01", "A", "Phòng 1, ánh sáng ban ngày", _CHEAT_COMMON,
     ["PHONE_HOLD", "N_WRITE", "LOOK_LEFT", "HANDS_UNDER", "N_DRINK", "HAND_EAR", "BOOK_DESK",
      "N_THINK_UP", "LEAVE", "GLANCES", "N_CHIN"], 101),
    ("s02", "A", "Phòng 1, ánh sáng ban ngày", _CHEAT_COMMON,
     ["PERSON2", "N_KEYBOARD", "PHONE_UNDER", "LOOK_RIGHT", "N_SCRATCH", "NOTE_HOLD", "LEAVE",
      "HAND_MOUTH", "N_WRITE", "GLANCES", "LOOK_LAP", "PHONE_DESK"], 102),
    ("s03", "A", "Phòng 1, buổi tối, đèn trần", _CHEAT_COMMON,
     ["GLANCES", "N_STRETCH", "BOOK_DESK", "HANDS_UNDER", "N_THINK_UP", "PHONE_HOLD", "LEAVE",
      "N_GLANCE2", "HAND_EAR", "PERSON2"], 103),
    ("s04", "B", "Phòng 2, ánh sáng ban ngày", _CHEAT_COMMON,
     ["LOOK_LEFT", "N_WRITE", "PHONE_DESK", "HAND_MOUTH", "BOOK_HOLD", "N_CHIN", "LOOK_LAP",
      "PERSON2", "NOTE_HOLD", "N_DRINK", "PHONE_UNDER", "LEAVE"], 104),
    ("s05", "B", "Phòng 2, ánh sáng ban ngày", _CHEAT_COMMON,
     ["PERSON2", "PHONE_HOLD", "N_KEYBOARD", "HANDS_UNDER", "GLANCES", "N_SCRATCH", "BOOK_DESK",
      "LEAVE", "LOOK_RIGHT", "N_LIGHT", "HAND_EAR"], 105),
    ("s06", "B", "Phòng 2, buổi tối, đèn bàn vàng", _CHEAT_COMMON,
     ["LEAVE", "N_WRITE", "PHONE_UNDER", "NOTE_HOLD", "N_THINK_UP", "LOOK_LEFT", "BOOK_HOLD",
      "HAND_MOUTH", "GLANCES", "N_PASSBY", "LOOK_LAP", "PHONE_DESK"], 106),
    ("s07", "C", "Phòng 1, ánh sáng ban ngày, đeo kính", _CHEAT_COMMON,
     ["HAND_EAR", "N_CHIN", "BOOK_DESK", "PHONE_HOLD", "N_WRITE", "PERSON2", "HANDS_UNDER",
      "N_GLANCE2", "GLANCES", "LOOK_RIGHT"], 107),
    ("s08", "C", "Phòng 2, buổi tối, đèn trần", _CHEAT_COMMON,
     ["PHONE_DESK", "N_DRINK", "LOOK_LAP", "LEAVE", "BOOK_HOLD", "N_KEYBOARD", "NOTE_HOLD",
      "PERSON2", "HAND_MOUTH", "N_STRETCH", "PHONE_UNDER", "LOOK_LEFT"], 108),
    ("s09", "A", "Phòng 2, ánh sáng ban ngày", _CHEAT_COMMON,
     ["GLANCES", "N_WRITE", "HANDS_UNDER", "PERSON2", "N_THINK_UP", "BOOK_DESK", "PHONE_HOLD",
      "N_SCRATCH", "HAND_EAR", "LEAVE"], 109),
    ("s10", "B", "Phòng 1, buổi tối, đèn trần", _CHEAT_COMMON,
     ["LOOK_RIGHT", "N_CHIN", "PHONE_UNDER", "NOTE_HOLD", "N_PASSBY", "BOOK_HOLD", "LOOK_LAP",
      "PHONE_DESK", "N_DRINK", "HAND_MOUTH", "PERSON2", "GLANCES"], 110),
    ("s11", "C", "Phòng 1, ánh sáng ban ngày",
     "Thi BÌNH THƯỜNG hoàn toàn — chỉ có các động tác dễ gây nhầm, không gian lận",
     ["N_WRITE", "N_THINK_UP", "N_DRINK", "N_KEYBOARD", "N_CHIN", "N_SCRATCH", "N_STRETCH",
      "N_GLANCE2", "N_WRITE", "N_KEYBOARD", "N_LIGHT", "N_CHIN"], 111),
    ("s12", "A", "Phòng 2, buổi tối, đèn bàn vàng",
     "Thi BÌNH THƯỜNG hoàn toàn — chỉ có các động tác dễ gây nhầm, không gian lận",
     ["N_KEYBOARD", "N_WRITE", "N_CHIN", "N_DRINK", "N_PASSBY", "N_THINK_UP", "N_GLANCE2",
      "N_STRETCH", "N_WRITE", "N_SCRATCH", "N_CHIN", "N_KEYBOARD"], 112),
]]
SC_BY_CODE = {s.code: s for s in SCENARIOS}


# ---------------------------------------------------------------------------------------------
def validate(scenarios: list[Scenario] = SCENARIOS) -> list[str]:
    """Trả về danh sách lỗi (rỗng = hợp lệ)."""
    errs = []
    for a in ACTIONS.values():
        for lb in a.labels:
            if lb not in BEHAVIORS:
                errs.append(f"{a.code}: nhãn {lb} không có trong luật")
            elif lb in T_SINGLE and a.dur < T_SINGLE[lb] + SAFETY_S:
                errs.append(f"{a.code}: {a.dur}s quá ngắn cho {lb} (t_single={T_SINGLE[lb]}s)")
    cov = coverage(scenarios)
    for b in BEHAVIORS:
        if cov[b] < MIN_PER_BEHAVIOR:
            errs.append(f"{b}: chỉ có {cov[b]} lần (< {MIN_PER_BEHAVIOR})")
    for s in scenarios:
        for c in s.actions:
            if c not in ACTIONS:
                errs.append(f"{s.code}: động tác {c} không tồn tại")
    return errs


def coverage(scenarios: list[Scenario] = SCENARIOS) -> Counter:
    return Counter(lb for s in scenarios for lb, _, _ in s.labels())


def mmss(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


# ---------------------------------------------------------------------------------------------
def write_scenario(s: Scenario, out: Path) -> None:
    d = out / s.code
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "labels.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["type", "start", "end"])
        for lb, st, en in s.labels():
            w.writerow([lb, f"{st:.1f}", f"{en:.1f}"])
    meta = {"desk_line": 0.62, "actor": s.actor, "setting": s.setting, "scenario": s.code,
            "note": "Mẫu — `apply` sẽ ghi bản cuối vào thư mục bản ghi"}
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [f"# Kịch bản {s.code} — người diễn {s.actor}", "",
             f"- **Bối cảnh:** {s.setting}", f"- **Ghi chú:** {s.note}",
             f"- **Thời lượng:** {mmss(s.duration)} ({s.duration:.0f} s)",
             f"- **Chuẩn bị:** {', '.join(s.props()) or 'không cần đạo cụ'}", "",
             "Mốc 0:00 = lúc thí sinh **vỗ tay một cái** (cả hai camera phải thấy). "
             "Trong các đoạn *làm bài bình thường*: nhìn màn hình, tay trên bàn/bàn phím, không làm gì thêm.", "",
             "Chạy lời nhắc tự động: `python -m eval.kich_ban cue " + s.code + "`", "",
             "| Thời gian | Động tác | Cách làm | Nhãn |", "|---|---|---|---|"]
    for st, en, a in s.timeline:
        if a is None:
            what = "Nhìn thẳng màn hình, giữ yên (lấy tư thế chuẩn)" if st == 0 else "Làm bài bình thường"
            lines.append(f"| {mmss(st)}–{mmss(en)} | *{what}* | | |")
        else:
            how = a.how + ("" if not a.steps else " Nhắc: " + "; ".join(f"+{t:g}s {m}" for t, m in a.steps))
            tag = ", ".join(f"`{x}`" for x in a.labels) if a.labels else "*(gây nhầm — không nhãn)*"
            lines.append(f"| {mmss(st)}–{mmss(en)} | **{a.name}** | {how} | {tag} |")
    (d / "kich_ban.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_readme(out: Path) -> None:
    cov = coverage()
    total = sum(s.duration for s in SCENARIOS)
    L = ["# Bộ kịch bản quay dữ liệu đánh giá", "",
         "> Tệp này được sinh bởi `python -m eval.kich_ban gen` — sửa kịch bản trong `eval/kich_ban.py`, "
         "đừng sửa tay.", "",
         f"{len(SCENARIOS)} kịch bản, tổng {total / 60:.0f} phút; 3 người diễn (A, B, C), 2 phòng, "
         "ánh sáng ngày/tối. `s11`, `s12` là thi bình thường hoàn toàn để đo báo động nhầm.", "",
         "## 1. Bố trí", "",
         "- **Webcam (main):** camera laptop, chính diện như khi thi.",
         "- **Điện thoại camera phụ (side):** đặt ở **cạnh ngắn của bàn**, cao hơn mặt bàn ~30–50 cm (giá đỡ "
         "hoặc chồng sách), hướng chéo xuống để thấy **hai tay, mặt bàn và khoảng giữa mép bàn với đùi** "
         "(như Phụ lục B của báo cáo). Giữ cố định suốt buổi; giữa các buổi đổi sang bên trái/phải. Ghi vị trí "
         "mép bàn trên ảnh (tỷ lệ chiều cao 0–1) vào `desk_line`.",
         "- **Đạo cụ:** một **điện thoại thứ hai** (điện thoại kia đang làm camera), sách/vở, tờ giấy nhỏ, giấy "
         "nháp + bút, chai nước. Cần **người phụ** cho `PERSON2`, `N_PASSBY`.",
         "- **Quay qua hệ thống (khuyến nghị):** tạo ca thi, tick *Ghi toàn bộ khung hình*, thí sinh vào thi "
         "như bình thường; bản ghi nằm ở `backend/data/recordings/attempt_<id>_<thời gian>/`.",
         "", "## 2. Quy tắc khi diễn", "",
         "1. Bắt đầu: người cầm giờ chạy `python -m eval.kich_ban cue sXX`, đếm 3-2-1, thí sinh **vỗ tay** = mốc 0:00.",
         "2. 20 s đầu nhìn thẳng màn hình, ngồi yên — hệ thống lấy tư thế đầu chuẩn.",
         "3. Bắt đầu/kết thúc động tác **đúng lúc nghe nhắc**; làm rõ ràng, không nửa vời.",
         "4. Ngoài các đoạn diễn: nhìn màn hình, tay trên bàn/bàn phím. Nếu lỡ làm thêm hành vi (cúi lâu, "
         "quay đầu...) thì ghi lại để sửa nhãn — vì cảnh báo không có nhãn sẽ bị tính là báo động nhầm.",
         "5. Diễn sai nhiều → quay lại cả kịch bản (rẻ hơn sửa nhãn).",
         "", "## 3. Danh mục động tác", "",
         "| Mã | Động tác | Thời lượng | Nhãn | Cách làm |", "|---|---|---|---|---|"]
    for a in ACTIONS.values():
        tag = ", ".join(a.labels) if a.labels else "— (gây nhầm)"
        L.append(f"| `{a.code}` | {a.name} | {a.dur} s | {tag} | {a.how} |")
    L += ["", "Một số động tác **kéo theo nhiều nhãn** vì về mặt vật lý không tách được (vd. xem điện thoại dưới "
          "gầm bàn = có điện thoại + tay dưới bàn + cúi nhìn xuống). Các động tác `N_*` cố ý đủ dài để vượt ngưỡng "
          "khi chỉ có 1 camera — mục đích là đo khả năng camera phụ **phản bác** báo động nhầm.",
          "", "## 4. Độ phủ (số lần mỗi hành vi xuất hiện)", "",
          "| Hành vi | Số lần | Ngưỡng 1 camera |", "|---|---|---|"]
    for b in BEHAVIORS:
        L.append(f"| `{b}` | {cov[b]} | {str(T_SINGLE[b]) + ' s' if b in T_SINGLE else '5 lần liếc / 30 s'} |")
    L += ["", "## 5. Danh sách kịch bản", "", "| Mã | Người diễn | Bối cảnh | Thời lượng | Số đoạn có nhãn |",
          "|---|---|---|---|---|"]
    for s in SCENARIOS:
        n = sum(1 for _, _, a in s.timeline if a and a.labels)
        L.append(f"| [{s.code}]({s.code}/kich_ban.md) | {s.actor} | {s.setting} | {mmss(s.duration)} | {n} |")
    L += ["", "## 6. Sau khi quay", "", "```powershell", "cd backend",
          "# 1) Video xem trước 2 camera có in thời gian -> mở bằng VLC, tìm khung hình VỖ TAY",
          ".venv\\Scripts\\python -m eval.kich_ban preview data\\recordings\\attempt_5_20261210_140000",
          "# 2) Gắn nhãn đã dịch theo mốc vỗ tay (vd. vỗ tay ở giây 4,3) + chép sang data\\eval\\s01",
          ".venv\\Scripts\\python -m eval.kich_ban apply s01 data\\recordings\\attempt_5_20261210_140000 "
          "--clap 4.3 --desk-line 0.6 --dest data\\eval\\s01",
          "# 3) Chạy lại preview trên data\\eval\\s01: nhãn hiện trên video -> soát, sửa labels.csv nếu lệch",
          "# 4) Đánh giá",
          ".venv\\Scripts\\python -m eval.run_offline data\\eval\\s01 data\\eval\\s02 ...",
          ".venv\\Scripts\\python -m eval.evaluate eval\\results --latex ..\\report\\Bang", "```", "",
          "Quay bằng ứng dụng camera (main.mp4 + side.mp4) cũng được: `preview` trên thư mục chứa 2 video, đọc "
          "thời điểm vỗ tay ở **từng** camera, rồi `apply ... --clap <t_main> --clap-side <t_side>` "
          "(tự tính `side_offset_s`).", ""]
    (out / "README.md").write_text("\n".join(L), encoding="utf-8")


def cmd_gen(args) -> None:
    errs = validate()
    if errs:
        sys.exit("Kịch bản không hợp lệ:\n  " + "\n  ".join(errs))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for s in SCENARIOS:
        write_scenario(s, out)
    write_readme(out)
    print(f"Đã ghi {len(SCENARIOS)} kịch bản vào {out}")
    for b, n in coverage().most_common():
        print(f"  {b:16s} {n}")


# ---------------------------------------------------------------------------------------------
def cmd_cue(args) -> None:
    s = SC_BY_CODE[args.scenario]
    cues: list[tuple[float, str]] = []
    for st, en, a in s.timeline:
        if a is None:
            cues.append((st, "VỖ TAY — nhìn thẳng màn hình, giữ yên" if st == 0 else "làm bài bình thường"))
        else:
            cues.append((st, f"▶ {a.name.upper()}: {a.how}"))
            cues += [(st + t, f"   · {m}") for t, m in a.steps if t > 0]
    cues.append((s.duration, "■ HẾT KỊCH BẢN — dừng ghi"))
    nxt = {i: next((c for c in cues[i + 1:] if c[1].startswith("▶")), None) for i in range(len(cues))}
    print(f"Kịch bản {s.code} ({mmss(s.duration)}). Ctrl+C để dừng.")
    for k in (3, 2, 1):
        print(f"  {k}...", flush=True)
        time.sleep(1)
    t0 = time.monotonic()
    for i, (t, msg) in enumerate(cues):
        while time.monotonic() - t0 < t:
            time.sleep(0.05)
        print(f"\a[{mmss(t)}] {msg}", flush=True)
        n = nxt[i]
        if n and msg.startswith("làm bài"):
            print(f"         (tiếp theo lúc {mmss(n[0])}: {n[1][2:].split(':')[0]})", flush=True)


# ---------------------------------------------------------------------------------------------
def cmd_preview(args) -> None:
    import cv2
    import numpy as np

    from eval.dataset import load_scenario

    sc = load_scenario(Path(args.dir))
    out = Path(args.out) if args.out else Path(args.dir) / "preview.mp4"
    h, fps = 360, args.fps
    writer = None
    blank = None
    t, n = 0.0, int(sc.duration * fps)
    for k in range(n):
        t = k / fps
        tiles = []
        for cam in ("main", "side"):
            img = None
            if cam in sc.cameras:
                r = sc.source(cam).frame_at(t)
                img = r[1] if r else None
            if img is None:
                img = blank if blank is not None else np.zeros((h, h * 4 // 3, 3), np.uint8)
            img = cv2.resize(img, (int(img.shape[1] * h / img.shape[0]), h))
            if blank is None:
                blank = np.zeros_like(img)
            cv2.putText(img, cam, (8, h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            tiles.append(img)
        frame = np.hstack(tiles)
        cv2.putText(frame, f"t = {t:7.1f} s", (8, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
        active = [lb.type for lb in sc.labels if lb.start <= t <= lb.end]
        if active:
            cv2.putText(frame, " + ".join(active), (8, 58), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
        if writer is None:
            writer = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), fps, (frame.shape[1], frame.shape[0]))
        writer.write(frame)
    if writer is not None:
        writer.release()
    print(f"Đã ghi {out} ({sc.duration:.0f} s, {len(sc.labels)} nhãn)")


def cmd_apply(args) -> None:
    s = SC_BY_CODE[args.scenario]
    src = Path(args.dir)
    dst = Path(args.dest) if args.dest else src
    if dst != src:
        if dst.exists() and any(dst.iterdir()) and not args.force:
            sys.exit(f"{dst} đã có dữ liệu — thêm --force để ghi đè")
        shutil.copytree(src, dst, dirs_exist_ok=True)
    if (dst / "labels.csv").exists() and not args.force:
        sys.exit(f"{dst / 'labels.csv'} đã tồn tại — thêm --force để ghi đè")
    with open(dst / "labels.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["type", "start", "end"])
        for lb, st, en in s.labels():
            w.writerow([lb, f"{st + args.clap:.1f}", f"{en + args.clap:.1f}"])
    meta_p = dst / "meta.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
    meta.update({"scenario": s.code, "actor": s.actor, "setting": s.setting, "clap_s": args.clap,
                 "desk_line": args.desk_line if args.desk_line is not None else meta.get("desk_line", 0.62)})
    if args.clap_side is not None:
        meta["side_offset_s"] = round(args.clap - args.clap_side, 3)
    meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Đã ghi {len(s.labels())} nhãn (dịch +{args.clap} s) và meta.json vào {dst}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen", help="sinh README + kịch bản + labels.csv")
    g.add_argument("--out", default=str(OUT_DIR))
    c = sub.add_parser("cue", help="đọc lời nhắc theo thời gian thực")
    c.add_argument("scenario", choices=list(SC_BY_CODE))
    p = sub.add_parser("preview", help="video xem trước 2 camera có in thời gian + nhãn")
    p.add_argument("dir")
    p.add_argument("--out")
    p.add_argument("--fps", type=float, default=10.0)
    a = sub.add_parser("apply", help="gắn labels.csv (dịch theo mốc vỗ tay) vào thư mục bản ghi")
    a.add_argument("scenario", choices=list(SC_BY_CODE))
    a.add_argument("dir")
    a.add_argument("--clap", type=float, required=True, help="thời điểm vỗ tay trên camera chính (giây, theo preview)")
    a.add_argument("--clap-side", type=float, help="thời điểm vỗ tay trên side.mp4 (chỉ khi quay bằng video rời)")
    a.add_argument("--desk-line", type=float)
    a.add_argument("--dest", help="chép bản ghi sang thư mục này trước khi gắn nhãn (vd. data/eval/s01)")
    a.add_argument("--force", action="store_true")
    args = ap.parse_args()
    {"gen": cmd_gen, "cue": cmd_cue, "preview": cmd_preview, "apply": cmd_apply}[args.cmd](args)


if __name__ == "__main__":
    main()
