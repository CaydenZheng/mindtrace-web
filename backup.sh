#!/usr/bin/env sh
# Consistent online SQLite backup with an explicitly selected source.
set -eu
umask 077
cd "$(dirname "$0")"

# Source selection is explicit. Discovery errors must never select a different DB.
MODE="${1:-}"
case "$MODE" in
  docker)
    BACKUP_DIR="${2:-backups}"
    command -v docker >/dev/null 2>&1 || { echo "Docker 不可用，备份失败" >&2; exit 1; }
    SERVICES=$(docker compose ps --status running --services) || exit 1
    printf '%s\n' "$SERVICES" | grep -qx backend || { echo "backend 未运行，备份失败" >&2; exit 1; }
    SOURCE="docker:backend:/data/mindtrace.db"
    ;;
  local)
    [ -n "${2:-}" ] || { echo "本地备份必须显式指定 SQLite 路径" >&2; exit 2; }
    SOURCE="$2"
    [ -f "$SOURCE" ] || { echo "指定数据库不存在" >&2; exit 1; }
    BACKUP_DIR="${3:-backups}"
    ;;
  *)
    echo "用法: ./backup.sh docker [目标目录] | ./backup.sh local <SQLite路径> [目标目录]" >&2
    exit 2
    ;;
esac
STAMP=$(date +%Y%m%d-%H%M%S)
BACKUP_FILE="${BACKUP_DIR}/mindtrace-${STAMP}-$$.db"
PARTIAL="${BACKUP_FILE}.partial"
mkdir -p "$BACKUP_DIR"
trap 'rm -f "$PARTIAL"' EXIT HUP INT TERM
echo "备份源：$SOURCE"
if [ "$MODE" = "docker" ]; then
  docker compose exec -T backend python sqlite_backup.py /data/mindtrace.db - > "$PARTIAL"
else
  "${PYTHON:-python3}" backend/sqlite_backup.py "$SOURCE" "$PARTIAL"
fi
mv "$PARTIAL" "$BACKUP_FILE"

if command -v openssl >/dev/null 2>&1 && [ -t 0 ]; then
  printf "是否加密备份？(y/N) "
  read -r ENCRYPT
  if [ "$ENCRYPT" = "y" ] || [ "$ENCRYPT" = "Y" ]; then
    PARTIAL="${BACKUP_FILE}.enc.partial"
    openssl enc -aes-256-cbc -pbkdf2 -salt -in "$BACKUP_FILE" -out "$PARTIAL"
    mv "$PARTIAL" "${BACKUP_FILE}.enc"
    rm -f "$BACKUP_FILE"
    BACKUP_FILE="${BACKUP_FILE}.enc"
  fi
fi
echo "备份完成：$BACKUP_FILE（源：$SOURCE，SQLite quick_check 已通过）"
if command -v sha256sum >/dev/null 2>&1; then sha256sum "$BACKUP_FILE"; fi
echo "恢复前停止后端，并另行备份当前数据库及其 -wal/-shm 文件。"
echo "加密备份先解密：openssl enc -d -aes-256-cbc -pbkdf2 -in <备份.db.enc> -out <恢复.db>"
echo "确认旧库连接全部关闭后，移走旧库及残留 -wal/-shm，再将恢复.db 放到原数据库路径。"
echo "Docker 数据库路径：backend:/data/mindtrace.db；本地：backend/mindtrace.db。完成后启动后端。"
