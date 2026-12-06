"""Cấu hình chung cho test: dùng thư mục dữ liệu tạm để không đụng DB thật trong backend/data."""
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="proctor_test_")
os.environ.setdefault("PROCTOR_DATA_DIR", _TMP)
os.environ.setdefault("APP_ENV", "dev")
