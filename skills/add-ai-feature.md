# Skill: add-ai-feature — 新增 AI 功能的标准工序

> 适用：低频复杂任务——新增一个完整的 AI 功能（模板 + 解析 + 路由 + 前端）。
> 与 edit-prompt（改已有模板）不同，这是全链路改动。**逐步执行，每步验证。**

## 工序

### ① 需求对齐（先对需求再动手，禁止脑补业务）

- 读 `docs/PRD.md` / `docs/ai功能.md` 确认功能定义；不确定处请示负责人
- 写清验收标准（输入 → 输出 → 存储 → 前端渲染）

### ② 入口规划（复用存量优先，先找再写）

| 内容          | 位置                                                                |
| ------------- | ------------------------------------------------------------------- |
| Prompt 模板   | `backend/ai/prompts/` 新文件 + `registry.py` 注册                   |
| 解析/降级     | `backend/ai/harness.py`（extract_json / 兜底 / 裁剪，复用现有工具） |
| 业务入口      | `backend/routers/` 新文件 + `main.py` 注册                          |
| 请求/响应模型 | `backend/schemas/`（Pydantic）                                      |
| ORM 模型      | `backend/models/` + `alembic/versions/` 新迁移（必须有 downgrade）  |
| 前端页面/API  | `src/app/` + `src/lib/api-client.ts` 加 API 对象                    |
| AI 调用       | 一律 `ai/client.py` 的 `call_ai_with_retry`，禁止绕过               |

### ③ 模板开发 checklist（对照标准开发须知 §6.3 逐项过）

- [ ] 模板注册到 registry + `variables` 列表完整（与调用处传参一致）
- [ ] 条件区块用 `{% if var %}`（Jinja2）
- [ ] 版本号 `1.0` 起步
- [ ] max_tokens / thinking / effort 定档（对照 skills/tune-ai-params.md 的定档表）
- [ ] 字数/格式后校验（裁剪、规范化）
- [ ] Hook 保护（`run_pre` + `request_type` 分桶，限流互不挤占）

### ④ 测试（golden tests 必须跟上）

- `backend/tests/` 新增：harness 级单测（固定输入 → 期望输出）+ 路由冒烟（AI 调用 mock，不依赖真实 key）
- 样例入库：典型输入 → 人工验收过的输出（随模板版本积累）

### ⑤ 验证

```bash
cd backend && python -m py_compile $(find . -name '*.py' -not -path '*__pycache__*')
cd backend && python -m pytest -q
npx tsc --noEmit
# AI 冒烟：真实调用，打印输出全文核对（不只是状态码）
```

### ⑥ 提交与文档

- 一个功能一个 commit；commit message：`feat: 新增 X 功能`
- 更新 `docs/项目说明.md`（五功能表/目录）；AI 改动记录到 `docs/ai功能优化8月3日.md`

## 验证清单（全部满足才算完成）

- [ ] 新模板注册成功（`get_latest(name)` 可取）
- [ ] 路由冒烟通过（AI mock）
- [ ] 真实 AI 调用输出全文核对（格式/字数/降级路径）
- [ ] pytest + tsc + py_compile 全绿
- [ ] 迁移有可用的 downgrade（如有建表）
- [ ] 文档已同步
