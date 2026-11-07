# MindTrace 前端镜像 — 多阶段构建（Docker 即开即用）
# 构建：npm ci → next build；运行：node 精简环境 → next start

# ---------- 构建阶段 ----------
FROM node:20-alpine AS builder
WORKDIR /app

# 先装依赖（利用层缓存）
COPY package.json package-lock.json ./
RUN npm ci

# 再拷贝源码构建
COPY . .
# NEXT_PUBLIC_* 在构建期内联进产物；Docker 部署默认同源（经 nginx 代理 /api/），留空即可
ARG NEXT_PUBLIC_API_BASE_URL=""
ENV NEXT_PUBLIC_API_BASE_URL=${NEXT_PUBLIC_API_BASE_URL}
RUN npm run build

# ---------- 运行阶段 ----------
FROM node:20-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production

# 仅安装生产依赖（next 运行时必需）
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts && npm cache clean --force

# 拷贝构建产物
COPY --from=builder /app/.next ./.next
COPY --from=builder /app/next.config.js ./
COPY --from=builder /app/next-env.d.ts ./
COPY --from=builder /app/tsconfig.json ./

EXPOSE 3000
CMD ["npm", "run", "start"]
