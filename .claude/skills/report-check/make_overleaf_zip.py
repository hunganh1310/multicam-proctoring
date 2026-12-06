"""Đóng gói report/ thành report_overleaf.zip (đường dẫn dùng '/', bỏ tệp phụ LaTeX) để tải lên Overleaf.

    python .claude/skills/report-check/make_overleaf_zip.py [report] [report_overleaf.zip]
"""
import sys
import zipfile
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

SKIP_SUFFIX = {".aux", ".log", ".out", ".toc", ".lof", ".lot", ".bbl", ".blg", ".fls", ".fdb_latexmk",
               ".synctex.gz", ".pdf", ".glo", ".gls", ".glg", ".ist", ".xdy", ".acn", ".acr", ".alg"}

src = Path(sys.argv[1] if len(sys.argv) > 1 else "report")
dst = Path(sys.argv[2] if len(sys.argv) > 2 else "report_overleaf.zip")
n = 0
with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted(src.rglob("*")):
        if p.is_file() and p.suffix not in SKIP_SUFFIX and not p.name.endswith(".synctex.gz"):
            z.write(p, p.relative_to(src).as_posix())
            n += 1
print(f"{dst}: {n} tệp, {dst.stat().st_size // 1024} KB")
