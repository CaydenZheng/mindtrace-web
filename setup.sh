#!/usr/bin/env sh
# ============================================================
# MindTrace 初始化脚本（W4.1，第 1 层交付）
# 用法：./setup.sh
#   1. 根目录 .env 不存在 → 从 .env.example 复制
#   2. 校验 AI_API_KEY 已填写（未填 → 清晰提示并退出）
#   3. JWT_SECRET 为空 → 生成随机值写入（已有则保留，避免密钥轮换）
# 无 python/node 依赖（openssl 或 /dev/urandom 生成随机密钥）
# Windows 用户请在 Git Bash 中运行
# ============================================================
set -e

cd "$(dirname "$0")"

ENV_FILE=".env"

echo "=== MindTrace 初始化 ==="

# ---- 1. .env 存在性 ----
if [ ! -f "$ENV_FILE" ]; then
  echo "[1/3] 未找到 .env，从 .env.example 复制…"
  cp .env.example "$ENV_FILE"
else
  echo "[1/3] .env 已存在"
fi

# ---- 2. AI_API_KEY 校验（唯一必填项） ----
AI_KEY=$(grep -E '^AI_API_KEY=' "$ENV_FILE" | head -1 | cut -d'=' -f2-)
if [ -z "$AI_KEY" ]; then
  echo ""
  echo "✗ 缺少 AI_API_KEY —— AI 功能（思考引导/回响/画像）依赖它工作。"
  echo ""
  echo "  1) 打开 https://platform.deepseek.com 注册并创建 API 密钥"
  echo "  2) 编辑 $ENV_FILE，把 AI_API_KEY= 后面的值替换为你的密钥"
  echo "  3) 重新运行 ./setup.sh"
  echo ""
  exit 1
fi
echo "[2/3] AI_API_KEY 已填写 ✓"

# ---- 3. JWT_SECRET ----
JWT=$(grep -E '^JWT_SECRET=' "$ENV_FILE" | head -1 | cut -d'=' -f2-)
if [ -n "$JWT" ]; then
  echo "[3/3] JWT_SECRET 已存在，保持不变 ✓"
else
  # 生成随机密钥：openssl 优先，/dev/urandom 兜底（均无 python 依赖）
  if command -v openssl >/dev/null 2>&1; then
    NEW_JWT=$(openssl rand -base64 48 | tr -d '\n')
  else
    NEW_JWT=$(od -An -N48 -tx1 /dev/urandom | tr -d ' \n')
  fi

  if grep -qE '^JWT_SECRET=' "$ENV_FILE"; then
    # macOS sed 需要 .bak 后缀，这里统一用 sed -i.bak + 删除临时文件
    sed -i.bak "s|^JWT_SECRET=.*|JWT_SECRET=${NEW_JWT}|" "$ENV_FILE" && rm -f "$ENV_FILE.bak"
  else
    echo "JWT_SECRET=${NEW_JWT}" >> "$ENV_FILE"
  fi
  echo "[3/3] 已生成随机 JWT_SECRET 并写入 .env ✓"
fi

echo ""
echo "=== 完成！下一步 ==="
echo "  docker compose up -d --build"
echo "  然后浏览器打开 http://localhost 注册账号即可开始使用"
