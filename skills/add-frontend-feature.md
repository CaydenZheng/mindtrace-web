# Skill: add-frontend-feature — 新增/修改前端页面或 API 调用的标准工序

> 适用：新增页面、改页面交互、加 API 调用对象（`src/app/`、`src/lib/api-client.ts`）。
> 高频任务。**先找现有模式复用，禁止自创风格。逐步执行，每步验证。**

## 前端约定（从现有页面提炼，新代码必须遵循）

### 样式体系

- Tailwind + CSS 变量：`bg-[var(--background)]` / `text-[var(--foreground)]` / `text-[var(--muted-foreground)]` / `border-[var(--border)]` / `bg-[var(--primary)]` / `bg-[var(--card)]` / `bg-[var(--secondary)]` / `bg-[var(--input-background)]` / `bg-[var(--switch-background)]`
- 页面根：`<div className="min-h-screen bg-[var(--background)]">`；内容容器：`max-w-2xl mx-auto px-4`
- 深色主题兼容：`dark:bg-[var(--card)]` 等 `dark:` 变体（跟随系统，无手动切换入口）

### 页面骨架（参考 src/app/settings/page.tsx / profile/page.tsx）

```tsx
"use client";
export default function XxxPage() {
  // 1. 整个页面用 <AuthGuard> 包裹（路由守卫）
  // 2. sticky header：返回按钮（ArrowLeft + router.push/back）+ 页面标题 + 右侧操作区
  // 3. 内容区 space-y-6 分 section；每个 section：bg-white/60 dark:bg-[var(--card)]/60 rounded-xl p-5 border border-[var(--border)]
  // 4. 加载态：loading 时渲染居中 loading 分支（先于主 return）
}
```

### API 调用（禁止页面内裸 fetch）

- 统一在 `src/lib/api-client.ts` 加 API 对象（`api.get/post/put/delete`），JWT 注入与 401 跳登录已封装
- 非 JSON 响应（如导出 md/txt）用 `{ rawResponse: true }` 选项
- 例外说明：`app/record/[id]/page.tsx` 的 generate-questions 为历史遗留裸 fetch，新代码一律走 api-client

### 复用组件与工具

- `@/app/components/AuthGuard`（路由守卫）、`@/app/components/ErrorBoundary`
- `@/lib/toast-utils`：`showError` / `showInfo`（不要自建 alert 弹层）
- 纯逻辑（计算/格式化/校验）抽到 `src/lib/*.ts` 并配 `.test.ts`（vitest，jsdom），页面组件保持薄

### 交互惯例

- 即时保存：开关类（自动引导/脱敏）→ 变更即调 `preferencesApi.update`，失败回滚开关
- 显式保存：批量参数（AI 参数调配器）→ 草稿 state + 「保存」按钮 + 失败恢复草稿
- 已改标记：与已保存值不同时显示（琥珀色）

## 工序

### ① 找参考（动手前必做）

- 读 `src/app/` 下最接近的现有页面（设置/画像/搜索），确认骨架与交互模式
- 新页面路径按功能命名（如 `app/xxx/page.tsx`）

### ② 加 API 对象（如需要）

- 在 `src/lib/api-client.ts` 对应资源区加 `xxxApi` 对象；类型用 `any` 与现有风格一致，或补类型

### ③ 建页面

- 按上述骨架实现；状态用 useState/useEffect 与现有页面一致（无全局状态库）

### ④ 校验

```bash
npx tsc --noEmit          # 必须全过
npx vitest run            # 新增纯逻辑必须配 .test.ts
```

### ⑤ 提交

- `git add` 仅涉及文件；commit message：`feat: 新增 X 页面` / `fix: 修复 X 页面问题`

## 验证清单（全部满足才算完成）

- [ ] tsc 全过；新增纯逻辑有单测
- [ ] 页面骨架/样式变量与现有页面一致（无自创风格）
- [ ] API 调用走 api-client（无新增裸 fetch）
- [ ] 交互遵循即时保存/显式保存惯例
- [ ] 未把 docs/、.env、*.db 加进 git
