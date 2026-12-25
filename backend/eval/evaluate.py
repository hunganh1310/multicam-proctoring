"""Chấm điểm kết quả phát lại so với nhãn: precision/recall/F1 theo loại hành vi, tỷ lệ báo động
nhầm 1 camera vs 2 camera, độ trễ cảnh báo, hiệu năng. Xuất Markdown và bảng LaTeX cho báo cáo.

    python -m eval.evaluate eval/results [--latex ../report/Bang]

Quy tắc ghép (event-level):
  * Một cảnh báo loại X là đúng (TP) nếu thời điểm phát cảnh báo nằm trong
    [start - tol_before, end + tol_after] của một nhãn cùng loại X chưa được ghép.
  * Nhãn không được ghép -> FN; cảnh báo không ghép được -> FP (báo động nhầm).
  * Precision = TP_alert / số cảnh báo ; Recall = số nhãn được phát hiện / số nhãn.
  * False alarm rate = FP / số phút video.
  * Độ trễ cảnh báo = alert_ts - start của nhãn (chỉ tính TP).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.risk.rules import PATTERN_LABELS, RULES  # noqa: E402

# Hành vi được chấm = các luật theo thời gian + sự kiện theo mẫu (GAZE_REPEATED).
# Nhãn/cảnh báo ngoài danh sách này (luật đã bỏ trong RETIRED_LABELS, còn ở labels.csv cũ) không được chấm.
BEHAVIORS = [r.type for r in RULES] + list(PATTERN_LABELS)
LABEL_VI = {r.type: r.label for r in RULES} | {k: v[0] for k, v in PATTERN_LABELS.items()}
TOL_BEFORE = 1.0
TOL_AFTER = 3.0


def match(events: list[dict], labels: list[dict]) -> dict:
    stats = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0, "n_labels": 0, "n_alerts": 0, "latency": []})
    for b in BEHAVIORS:
        evs = sorted((e for e in events if e["type"] == b), key=lambda e: e["alert_ts"])
        lbs = sorted((lb for lb in labels if lb["type"] == b), key=lambda lb: lb["start"])
        used = [False] * len(lbs)
        st = stats[b]
        st["n_labels"] += len(lbs)
        st["n_alerts"] += len(evs)
        for e in evs:
            hit = None
            for i, lb in enumerate(lbs):
                if lb["start"] - TOL_BEFORE <= e["alert_ts"] <= lb["end"] + TOL_AFTER:
                    if not used[i]:
                        hit = i
                        break
                    hit = -1  # trùng một nhãn đã ghép: cảnh báo lặp, không tính FP
            if hit is None:
                st["fp"] += 1
            elif hit >= 0:
                used[hit] = True
                st["tp"] += 1
                st["latency"].append(e["alert_ts"] - lbs[hit]["start"])
            else:
                st["n_alerts"] -= 1
        st["fn"] += used.count(False)
    return stats


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f


def aggregate(results: list[dict]) -> dict:
    agg: dict = {}
    minutes = sum(r["duration"] for r in results) / 60.0
    for mode in ("main", "main+side"):
        tot = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0, "n_labels": 0, "n_alerts": 0, "latency": []})
        n_runs = 0
        mins = 0.0
        for r in results:
            if mode not in r["events"]:
                continue
            n_runs += 1
            mins += r["duration"] / 60.0
            for b, st in match(r["events"][mode], r["labels"]).items():
                for k in ("tp", "fp", "fn", "n_labels", "n_alerts"):
                    tot[b][k] += st[k]
                tot[b]["latency"] += st["latency"]
        if not n_runs:
            continue
        rows = {}
        T = {"tp": 0, "fp": 0, "fn": 0}
        lat_all = []
        for b in BEHAVIORS:
            st = tot[b]
            p, rc, f = prf(st["tp"], st["fp"], st["fn"])
            rows[b] = {**{k: st[k] for k in ("tp", "fp", "fn", "n_labels")}, "precision": p, "recall": rc, "f1": f,
                       "latency_mean": statistics.fmean(st["latency"]) if st["latency"] else None}
            for k in T:
                T[k] += st[k]
            lat_all += st["latency"]
        p, rc, f = prf(T["tp"], T["fp"], T["fn"])
        agg[mode] = {"rows": rows, "total": {**T, "precision": p, "recall": rc, "f1": f,
                                             "fa_per_min": T["fp"] / mins if mins else 0.0,
                                             "latency_mean": statistics.fmean(lat_all) if lat_all else None,
                                             "minutes": mins}}
    agg["minutes"] = minutes
    perf = [r["perf"] for r in results if r.get("perf")]
    if perf:
        agg["perf"] = {
            "pipeline_fps": statistics.fmean(p["pipeline_fps"] for p in perf),
            "cpu_mean_pct": statistics.fmean(p.get("cpu_mean_pct", 0) for p in perf),
            "ram_max_mb": max(p.get("ram_max_mb", 0) for p in perf),
            "modules": _merge_modules([p["modules"] for p in perf]),
        }
    return agg


def _merge_modules(mods: list[dict]) -> dict:
    out = {}
    for name in {k for m in mods for k in m}:
        vals = [m[name] for m in mods if name in m]
        n = sum(v["n"] for v in vals)
        out[name] = {"mean": sum(v["mean"] * v["n"] for v in vals) / n, "p95": max(v["p95"] for v in vals), "n": n}
    return out


def fmt(x, pct=False):
    if x is None:
        return "--"
    return f"{x * 100:.1f}" if pct else f"{x:.2f}"


def to_markdown(agg: dict) -> str:
    lines = [f"# Kết quả đánh giá ({agg['minutes']:.1f} phút video)\n"]
    for mode, d in agg.items():
        if mode not in ("main", "main+side"):
            continue
        lines += [f"## Cấu hình: {mode}\n", "| Hành vi | Nhãn | TP | FP | FN | P (%) | R (%) | F1 (%) | Trễ TB (s) |", "|---|---|---|---|---|---|---|---|---|"]
        for b, r in d["rows"].items():
            lines.append(f"| {LABEL_VI[b]} | {r['n_labels']} | {r['tp']} | {r['fp']} | {r['fn']} | {fmt(r['precision'], 1)} | {fmt(r['recall'], 1)} | {fmt(r['f1'], 1)} | {fmt(r['latency_mean'])} |")
        t = d["total"]
        lines.append(f"| **Tổng** | | {t['tp']} | {t['fp']} | {t['fn']} | {fmt(t['precision'], 1)} | {fmt(t['recall'], 1)} | {fmt(t['f1'], 1)} | {fmt(t['latency_mean'])} |")
        lines.append(f"\nBáo động nhầm: **{t['fa_per_min']:.2f} lần/phút**\n")
    if "perf" in agg:
        p = agg["perf"]
        lines += ["## Hiệu năng\n", f"- Vòng xử lý/giây (2 camera): {p['pipeline_fps']:.1f}",
                  f"- CPU trung bình: {p['cpu_mean_pct']:.1f}% · RAM tối đa: {p['ram_max_mb']:.0f} MB", "", "| Module | TB (ms) | p95 (ms) |", "|---|---|---|"]
        for k, v in sorted(p["modules"].items()):
            lines.append(f"| {k} | {v['mean']:.1f} | {v['p95']:.1f} |")
    return "\n".join(lines) + "\n"


def to_latex(agg: dict, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    m1, m2 = agg.get("main"), agg.get("main+side")
    if m1 and m2:
        rows = []
        for b in BEHAVIORS:
            a, c = m1["rows"][b], m2["rows"][b]
            if a["n_labels"] == 0 and a["tp"] + a["fp"] + c["fp"] == 0:
                continue
            rows.append(f"{LABEL_VI[b]} & {a['n_labels']} & {fmt(a['precision'], 1)} & {fmt(a['recall'], 1)} & {fmt(a['f1'], 1)}"
                        f" & {fmt(c['precision'], 1)} & {fmt(c['recall'], 1)} & {fmt(c['f1'], 1)} \\\\")
        t1, t2 = m1["total"], m2["total"]
        rows.append("\\hline")
        rows.append(f"\\textbf{{Tổng}} & {t1['tp'] + t1['fn']} & {fmt(t1['precision'], 1)} & {fmt(t1['recall'], 1)} & {fmt(t1['f1'], 1)}"
                    f" & {fmt(t2['precision'], 1)} & {fmt(t2['recall'], 1)} & {fmt(t2['f1'], 1)} \\\\")
        (out / "ket_qua_prf.tex").write_text(
            "% Sinh tự động bởi eval/evaluate.py\n" + "\n".join(rows) + "\n", encoding="utf-8")
        (out / "ket_qua_fa.tex").write_text(
            "% Sinh tự động bởi eval/evaluate.py\n"
            f"1 camera (webcam) & {t1['fp']} & {t1['fa_per_min']:.2f} & {fmt(t1['latency_mean'])} \\\\\n"
            f"2 camera (webcam + điện thoại) & {t2['fp']} & {t2['fa_per_min']:.2f} & {fmt(t2['latency_mean'])} \\\\\n",
            encoding="utf-8")
    if "perf" in agg:
        names = {"face_yunet": "YuNet (phát hiện mặt)", "face_sface": "SFace (xác thực)", "headpose_mediapipe": "Face Landmarker (head pose + gaze)",
                 "hands_mediapipe": "Hand Landmarker", "yolo": "YOLO11n", "pipeline_total": "Toàn bộ một vòng (2 camera)"}
        rows = [f"{names.get(k, k)} & {v['mean']:.1f} & {v['p95']:.1f} \\\\" for k, v in sorted(agg["perf"]["modules"].items())]
        (out / "hieu_nang_module.tex").write_text("% Sinh tự động bởi eval/evaluate.py\n" + "\n".join(rows) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("results_dir", type=Path)
    ap.add_argument("--latex", type=Path, default=None)
    args = ap.parse_args()
    results = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(args.results_dir.glob("*/result.json"))]
    if not results:
        sys.exit("Không có result.json nào – chạy eval.run_offline trước")
    agg = aggregate(results)
    md = to_markdown(agg)
    (args.results_dir / "summary.md").write_text(md, encoding="utf-8")
    (args.results_dir / "summary.json").write_text(json.dumps(agg, indent=2, ensure_ascii=False), encoding="utf-8")
    print(md)
    if args.latex:
        to_latex(agg, args.latex)
        print("Đã ghi bảng LaTeX vào", args.latex)


if __name__ == "__main__":
    main()
