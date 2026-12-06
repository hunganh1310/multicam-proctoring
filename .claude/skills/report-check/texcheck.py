"""Kiểm tra tĩnh quyển đồ án: ngoặc nhọn, cặp begin/end, \\ref thiếu nhãn, \\cite thiếu khóa, số \\TODO.

    python .claude/skills/report-check/texcheck.py report
"""
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
root = Path(sys.argv[1] if len(sys.argv) > 1 else "report")
files = [root / "DoAn.tex", root / "Bia.tex", root / "Bia_lot.tex", root / "Tu_viet_tat.tex"] + sorted((root / "Chuong").glob("*.tex"))
labels, refs, cites = set(), set(), set()
todos: dict[str, int] = {}
bib = set(re.findall(r"@\w+\{([^,]+),", (root / "Danh_sach_tai_lieu_tham_khao.bib").read_text(encoding="utf-8")))
ok = True
for f in files:
    s = f.read_text(encoding="utf-8")
    s_nc = re.sub(r"(?<!\\)%.*", "", s)  # bỏ comment
    s_nc2 = s_nc.replace(r"\{", "").replace(r"\}", "")
    depth = 0
    for i, ch in enumerate(s_nc2):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                print(f"{f.name}: thừa '}}' gần ký tự {i}: {s_nc2[max(0,i-60):i+10]!r}")
                ok = False
                depth = 0
    if depth != 0:
        print(f"{f.name}: lệch ngoặc nhọn {depth}")
        ok = False
    stack = []
    for m in re.finditer(r"\\(begin|end)\{([^}]+)\}", s_nc):
        kind, env = m.groups()
        if kind == "begin":
            stack.append(env)
        else:
            if not stack or stack[-1] != env:
                print(f"{f.name}: \\end{{{env}}} không khớp (stack={stack[-3:]})")
                ok = False
            else:
                stack.pop()
    if stack:
        print(f"{f.name}: môi trường chưa đóng {stack}")
        ok = False
    labels |= set(re.findall(r"\\label\{([^}]+)\}", s_nc))
    refs |= set(re.findall(r"\\ref\{([^}]+)\}", s_nc))
    for c in re.findall(r"\\cite\{([^}]+)\}", s_nc):
        cites |= {x.strip() for x in c.split(",")}
    n_todo = len(re.findall(r"\\TODO\b", s_nc))
    if n_todo and f.name != "DoAn.tex":
        todos[f.name] = n_todo
missing_ref = refs - labels
missing_cite = cites - bib
print("Thiếu nhãn cho \\ref:", sorted(missing_ref))
print("Thiếu khóa trích dẫn:", sorted(missing_cite))
print("Khóa bib không dùng:", sorted(bib - cites))
print(f"\\TODO còn lại: {sum(todos.values())}", todos)
print("OK" if ok and not missing_ref and not missing_cite else "CÓ LỖI")
