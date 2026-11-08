#!/usr/bin/env sh
# ============================================================
# MindTrace 升级脚本
# 用法：./upgrade.sh
#   1. 创建升级前 SQLite 快照并记录旧代码版本，再 fast-forward 拉取代码
#   2. docker compose up -d --build 重建镜像（前端 next build + 后端依赖）
#   3. 等待 /api/health 就绪（数据库迁移由 backend 启动时自动执行 alembic upgrade head）
# 失败回退：先核对迁移兼容性；需要恢复数据库时按 README 停服并恢复快照
# ============================================================
set -eu
umask 077

cd "$(dirname "$0")"

echo "=== MindTrace 升级 ==="

# Backup must succeed before any code/container/migration change.
git diff --quiet && git diff --cached --quiet || {
  echo "工作区有未提交改动，升级中止，请先处理。" >&2
  exit 1
}
UPGRADE_DIR="backups/upgrade-$(date +%Y%m%d-%H%M%S)-$$"
mkdir -p "$UPGRADE_DIR"
git rev-parse HEAD > "$UPGRADE_DIR/revision-before.txt"
echo "[1/4] 升级前快照：$UPGRADE_DIR"
sh ./backup.sh docker "$UPGRADE_DIR" < /dev/null
echo "快照成功；之后若升级失败，先核对数据库迁移兼容性，再按 README 恢复。"
git pull --ff-only origin main
git rev-parse HEAD > "$UPGRADE_DIR/revision-after.txt"

# ---- 2. 重建并启动 ----
echo "[2/4] docker compose up -d --build …"
docker compose up -d --build

# ---- 3. 健康检查 ----
echo "[3/4] 等待服务就绪（含自动数据库迁移）…"
READY=""
for i in $(seq 1 30); do
  if curl -sf http://localhost/api/health >/dev/null 2>&1; then
    READY="yes"
    break
  fi
  sleep 1
done

if [ -z "$READY" ]; then
  echo "  ⚠ 30 秒内服务未就绪，请查看日志：docker compose logs backend"
  exit 1
fi
echo "  ✓ 后端健康检查通过（迁移已应用）"

# ---- 4. 完成 ----
echo "[4/4] 完成！"
echo "  当前版本：$(git log --oneline -1)"
echo "  浏览器打开 http://localhost 确认功能正常"
echo "  升级前版本与数据库快照：$UPGRADE_DIR"
echo "  回退前必须核对 schema/密码哈希兼容性；需要恢复数据时先停后端并按 README 操作。"
