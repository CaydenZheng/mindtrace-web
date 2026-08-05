## 改动说明

<!-- 这个 PR 做了什么？为什么？ -->

## 关联 Issue

<!-- 修复 #xxx / 关联 #xxx -->

## 校验清单

- [ ] 后端：`python -m py_compile $(find backend -name '*.py' -not -path '*__pycache__*')` 通过
- [ ] 后端：`cd backend && python -m pytest -q` 全绿
- [ ] 前端：`npx tsc --noEmit` 通过
- [ ] 前端：`npx vitest run` 全绿
- [ ] AI 行为改动：真实调用冒烟，打印输出全文核对（不只是状态码）

## UI 变更截图

<!-- 涉及前端改动时附上 before/after 截图 -->

## 补充说明

<!-- 其他需要 reviewer 关注的点 -->
