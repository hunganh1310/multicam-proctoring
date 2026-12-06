#!/usr/bin/env bash
# Sao lưu nhất quán CSDL SQLite (an toàn khi server đang chạy) vào /srv/thi/backups, giữ 7 bản mới nhất.
# Không sao lưu ảnh/clip bằng chứng (đã có snapshot EBS hằng ngày; bằng chứng tự xoá sau 30 ngày).
#   ./deploy/backup.sh
# Cron hằng ngày lúc 02:30 (crontab -e):
#   30 2 * * * /srv/thi/app/deploy/backup.sh >> /srv/thi/backups/backup.log 2>&1
set -euo pipefail

DATA_DIR="/srv/thi/data"
BACKUP_DIR="/srv/thi/backups"
DB_FILE="proctor.db"
KEEP=7
COMPOSE_FILE="docker-compose.prod.yml"

fail() { echo "[backup] LỖI: $*" >&2; exit 1; }

cd "$(dirname "$(readlink -f "$0")")/.."
[[ -f "$DATA_DIR/$DB_FILE" ]] || fail "không thấy $DATA_DIR/$DB_FILE"
mkdir -p "$BACKUP_DIR" 2>/dev/null || sudo mkdir -p "$BACKUP_DIR"

stamp="$(date +%Y%m%d-%H%M%S)"
out="$BACKUP_DIR/proctor-$stamp.db"
tmp_name=".backup-$stamp.db"

if command -v sqlite3 >/dev/null; then
  # Dùng API backup của SQLite: nhất quán kể cả khi đang ghi (WAL)
  sqlite3 "$DATA_DIR/$DB_FILE" ".backup '$out'"
else
  # Không có sqlite3 trên máy chủ: dùng Python trong container backend, ghi tạm vào /data rồi chuyển ra
  docker compose -f "$COMPOSE_FILE" exec -T backend python -c "
import sqlite3
src = sqlite3.connect('/data/$DB_FILE')
dst = sqlite3.connect('/data/$tmp_name')
with dst:
    src.backup(dst)
dst.close(); src.close()
"
  mv "$DATA_DIR/$tmp_name" "$out" 2>/dev/null || sudo mv "$DATA_DIR/$tmp_name" "$out"
fi

gzip -f "$out"
echo "[backup] đã tạo $out.gz ($(du -h "$out.gz" | cut -f1))"

# Giữ $KEEP bản mới nhất (tên có dấu thời gian nên sắp theo tên = theo thời gian)
mapfile -t old < <(ls -1 "$BACKUP_DIR"/proctor-*.db.gz 2>/dev/null | sort -r | tail -n +$((KEEP + 1)))
if (( ${#old[@]} > 0 )); then
  rm -f -- "${old[@]}"
  echo "[backup] đã xoá ${#old[@]} bản cũ"
fi
