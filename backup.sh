#!/usr/bin/env sh
# ============================================================
# MindTrace 数据备份脚本（W4.3，第 1 层交付）
# 用法：./backup.sh [目标目录]   （默认 backups/）
# SQLite 备份 = 复制文件。数据来源：
#   - Docker 部署：从 backend 容器 volume（/data/mindtrace.db）复制
#   - 本地开发：复制 backend/mindtrace.db
# 可选 AES-256 加密（openssl 可用时交互式询问）
# 提示：追求强一致快照时，可先 docker compose stop backend 再备份
# ============================================================
set -e

cd "$(dirname "$0")"

BACKUP_DIR="${1:-backups}"
STAMP=$(date +%Y%m%d-%H%M%S)
BACKUP_FILE="${BACKUP_DIR}/mindtrace-${STAMP}.db"

mkdir -p "$BACKUP_DIR"

echo "=== MindTrace 备份 ==="

# ---- 1. 定位数据库文件 ----
SRC=""
if command -v docker >/dev/null 2>&1 && docker compose ps --services 2>/dev/null | grep -q backend; then
  echo "[1/3] 从 Docker volume 备份（backend 容器 /data/mindtrace.db）…"
  if docker compose cp backend:/data/mindtrace.db "$BACKUP_FILE"; then
    SRC="docker"
  fi
fi

if [ -z "$SRC" ]; then
  if [ -f "backend/mindtrace.db" ]; then
    echo "[1/3] 从本地开发库备份（backend/mindtrace.db）…"
    cp backend/mindtrace.db "$BACKUP_FILE"
  else
    echo "✗ 未找到可备份的数据库（Docker 未运行，且 backend/mindtrace.db 不存在）"
    exit 1
  fi
fi

# ---- 2. 可选加密 ----
if command -v openssl >/dev/null 2>&1; then
  printf "是否加密备份？(y/N) "
  read -r ENCRYPT
  if [ "$ENCRYPT" = "y" ] || [ "$ENCRYPT" = "Y" ]; then
    openssl enc -aes-256-cbc -salt -in "$BACKUP_FILE" -out "${BACKUP_FILE}.enc"
    rm -f "$BACKUP_FILE"
    BACKUP_FILE="${BACKUP_FILE}.enc"
    echo "[2/3] 已加密（AES-256-CBC，请牢记密码，丢失无法恢复）"
  else
    echo "[2/3] 未加密"
  fi
else
  echo "[2/3] 未找到 openssl，跳过加密（备份未加密）"
fi

# ---- 3. 输出 ----
SIZE=$(du -h "$BACKUP_FILE" | cut -f1)
echo "[3/3] 备份完成：$BACKUP_FILE（$SIZE）"
echo ""
echo "=== 恢复方法 ==="
echo "  # Docker 部署：先停 backend，再覆盖，最后启动"
echo "  docker compose stop backend"
echo "  docker compose cp ${BACKUP_FILE##*/} backend:/data/mindtrace.db"
echo "  docker compose start backend"
echo "  # 本地开发：直接复制覆盖 backend/mindtrace.db 后重启后端即可"
