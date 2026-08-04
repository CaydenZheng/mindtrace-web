#!/usr/bin/env sh
# ============================================================
# MindTrace 升级脚本（W4.3，第 1 层交付）
# 用法：./upgrade.sh
#   1. git pull 拉取最新代码
#   2. docker compose up -d --build 重建镜像（前端 next build + 后端依赖）
#   3. 等待 /api/health 就绪（数据库迁移由 backend 启动时自动执行 alembic upgrade head）
# 失败回滚：git checkout <上一版本> && docker compose up -d --build
# ============================================================
set -e

cd "$(dirname "$0")"

echo "=== MindTrace 升级 ==="

# ---- 1. 拉取最新代码 ----
echo "[1/4] git pull …"
git pull origin main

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
echo "  如需回滚：git checkout <上一版本> && docker compose up -d --build"
