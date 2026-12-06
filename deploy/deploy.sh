#!/usr/bin/env bash
# Triển khai / cập nhật hệ thống trên EC2 (chạy lại nhiều lần được).
#   cd /srv/thi/app && ./deploy/deploy.sh            # git pull + build + khởi động + chờ healthcheck
#   ./deploy/deploy.sh --no-pull                      # bỏ qua git pull (vd đang thử sửa tại chỗ)
# Yêu cầu: Docker Engine + Compose plugin, user thuộc nhóm docker, file .env ở gốc repo.
set -euo pipefail

COMPOSE_FILE="docker-compose.prod.yml"
DATA_DIR="/srv/thi/data"
HEALTH_TIMEOUT=180   # giây
REQUIRED_VARS=(API_DOMAIN PROCTOR_SECRET_KEY PROCTOR_ADMIN_PASSWORD PROCTOR_CORS_ORIGINS PROCTOR_PUBLIC_BASE_URL)

DO_PULL=1
for arg in "$@"; do
  case "$arg" in
    --no-pull) DO_PULL=0 ;;
    -h|--help) sed -n '2,5p' "$0"; exit 0 ;;
    *) echo "Tham số không hợp lệ: $arg" >&2; exit 2 ;;
  esac
done

log()  { printf '\033[1;34m[deploy]\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31m[deploy] LỖI:\033[0m %s\n' "$*" >&2; exit 1; }

# Luôn chạy từ gốc repo
cd "$(dirname "$(readlink -f "$0")")/.."
REPO_DIR="$(pwd)"

command -v docker >/dev/null || fail "chưa cài Docker"
docker compose version >/dev/null 2>&1 || fail "chưa có Docker Compose plugin (docker compose)"
dc() { docker compose -f "$COMPOSE_FILE" "$@"; }

# 1. Kiểm tra .env (không in giá trị bí mật)
[[ -f .env ]] || fail "thiếu $REPO_DIR/.env — sao chép từ .env.example rồi điền giá trị thật"
env_value() {
  # Lấy giá trị của biến trong .env (dòng cuối cùng thắng), bỏ nháy bao quanh
  local v
  v="$(grep -E "^[[:space:]]*$1[[:space:]]*=" .env | tail -n1 | cut -d= -f2- || true)"
  v="${v%$'\r'}"; v="${v#"${v%%[![:space:]]*}"}"; v="${v%"${v##*[![:space:]]}"}"
  v="${v%\"}"; v="${v#\"}"; v="${v%\'}"; v="${v#\'}"
  printf '%s' "$v"
}
missing=()
for var in "${REQUIRED_VARS[@]}"; do
  val="$(env_value "$var")"
  if [[ -z "$val" || "$val" == *thay-bang* || "$val" == *"<"* ]]; then
    missing+=("$var")
  fi
done
(( ${#missing[@]} == 0 )) || fail "biến chưa đặt hoặc còn giá trị mẫu trong .env: ${missing[*]}"
API_DOMAIN="$(env_value API_DOMAIN)"
log ".env hợp lệ (API_DOMAIN=$API_DOMAIN)"

# 2. Thư mục dữ liệu trên máy chủ
if [[ ! -d "$DATA_DIR" ]]; then
  log "tạo $DATA_DIR"
  mkdir -p "$DATA_DIR" 2>/dev/null || sudo mkdir -p "$DATA_DIR"
fi

# 3. Lấy mã mới
if (( DO_PULL )); then
  if git rev-parse --is-inside-work-tree >/dev/null 2>&1 && git rev-parse --abbrev-ref '@{u}' >/dev/null 2>&1; then
    log "git pull --ff-only"
    git pull --ff-only
  else
    log "không có nhánh upstream — bỏ qua git pull"
  fi
fi
log "phiên bản: $(git rev-parse --short HEAD 2>/dev/null || echo 'không rõ')"

# 4. Build + khởi động (compose chỉ tạo lại container khi image/cấu hình đổi)
dc config --quiet || fail "$COMPOSE_FILE không hợp lệ"
log "build và khởi động container"
dc up -d --build --remove-orphans

# 5. Chờ backend healthy
cid="$(dc ps -q backend)"
[[ -n "$cid" ]] || { dc logs --tail=100 backend || true; fail "container backend không chạy"; }
log "chờ healthcheck backend (tối đa ${HEALTH_TIMEOUT}s)"
deadline=$(( SECONDS + HEALTH_TIMEOUT ))
status=""
while (( SECONDS < deadline )); do
  status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" 2>/dev/null || echo unknown)"
  case "$status" in
    healthy) break ;;
    exited|dead) break ;;
  esac
  sleep 5
done
if [[ "$status" != "healthy" ]]; then
  echo "----- log backend (200 dòng cuối) -----" >&2
  dc logs --tail=200 backend >&2 || true
  fail "backend không healthy (trạng thái: ${status:-không rõ})"
fi
log "backend healthy"

# 6. Kiểm tra qua HTTPS công khai (chỉ cảnh báo: lần đầu Caddy cần thời gian xin chứng chỉ)
if command -v curl >/dev/null; then
  if curl -fsS --max-time 20 "https://$API_DOMAIN/api/health" >/dev/null; then
    log "OK: https://$API_DOMAIN/api/health"
  else
    log "CẢNH BÁO: chưa truy cập được https://$API_DOMAIN/api/health — kiểm tra DNS/Security Group 80,443 và 'docker compose -f $COMPOSE_FILE logs caddy'"
  fi
fi

docker image prune -f >/dev/null 2>&1 || true
log "xong"
