"""Chạy server.

    python run.py              # HTTPS (mặc định, cần cho điện thoại) – tự sinh chứng chỉ nếu chưa có
    python run.py --http 8000  # HTTP chỉ dùng trên chính máy này (localhost vẫn được phép mở webcam)
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from app.config import get_settings  # noqa: E402
from app.utils import public_base_url  # noqa: E402

if __name__ == "__main__":
    s = get_settings()
    if "--http" in sys.argv:
        port = int(sys.argv[sys.argv.index("--http") + 1]) if len(sys.argv) > sys.argv.index("--http") + 1 else 8000
        print(f"Chế độ HTTP (chỉ localhost): http://localhost:{port}")
        uvicorn.run("app.main:app", host="127.0.0.1", port=port, ws_max_size=4 * 1024 * 1024)
        sys.exit(0)
    cert, key = ROOT / "certs" / "cert.pem", ROOT / "certs" / "key.pem"
    if not cert.exists():
        subprocess.check_call([sys.executable, str(ROOT / "scripts" / "gen_cert.py")])
    print(f"\n  Mở trên máy tính:  https://localhost:{s.port}\n  Địa chỉ cho điện thoại (QR): {public_base_url()}\n")
    uvicorn.run("app.main:app", host=s.host, port=s.port, ssl_certfile=str(cert), ssl_keyfile=str(key),
                ws_max_size=4 * 1024 * 1024, log_level="info")
