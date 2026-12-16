"""Chạy server.

    python run.py              # dev: HTTPS (cần cho điện thoại) – tự sinh chứng chỉ nếu chưa có
    python run.py --http 8000  # dev: HTTP chỉ dùng trên chính máy này (localhost vẫn được phép mở webcam)
    APP_ENV=production python run.py
                               # production: HTTP 0.0.0.0:8000 (PROCTOR_PORT) sau reverse proxy TLS,
                               # tin X-Forwarded-* (proxy_headers), không sinh chứng chỉ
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

WS_MAX = 4 * 1024 * 1024

if __name__ == "__main__":
    s = get_settings()
    if s.is_production:
        port = s.port if "port" in s.model_fields_set else 8000
        print(f"Production: http://0.0.0.0:{port} (sau reverse proxy). Frontend: {public_base_url()}")
        uvicorn.run("app.main:app", host="0.0.0.0", port=port, proxy_headers=True, forwarded_allow_ips="*",
                    ws_max_size=WS_MAX, log_level="info",
                    # Access log ghi nguyên query string (?token=, ?ticket=) -> tắt để không lộ token
                    access_log=False)
        sys.exit(0)
    if "--http" in sys.argv:
        port = int(sys.argv[sys.argv.index("--http") + 1]) if len(sys.argv) > sys.argv.index("--http") + 1 else 8000
        print(f"Chế độ HTTP (chỉ localhost): http://localhost:{port}")
        uvicorn.run("app.main:app", host="127.0.0.1", port=port, ws_max_size=WS_MAX)
        sys.exit(0)
    cert, key = ROOT / "certs" / "cert.pem", ROOT / "certs" / "key.pem"
    # Tạo CA nội bộ lần đầu; ký lại chứng chỉ server khi IP LAN đổi (CA giữ nguyên -> điện thoại không phải cài lại)
    subprocess.check_call([sys.executable, str(ROOT / "scripts" / "gen_cert.py"), "--if-needed"])
    print(f"\n  Mở trên máy tính:  https://localhost:{s.port}\n  Địa chỉ cho điện thoại (QR): {public_base_url()}"
          f"\n  Cài CA lên điện thoại (một lần): {public_base_url()}/api/system/ca.cer\n")
    uvicorn.run("app.main:app", host=s.host, port=s.port, ssl_certfile=str(cert), ssl_keyfile=str(key),
                ws_max_size=WS_MAX, log_level="info")
