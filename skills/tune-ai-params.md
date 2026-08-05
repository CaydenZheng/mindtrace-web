# Skill: tune-ai-params — 调整 AI 调用参数的标准工序

> 适用：调 max_tokens / thinking（思考开关）/ reasoning_effort / 字数上限。
> 高频任务。**逐步执行，每步验证。**

## 定档对照表（当前现状，改前先看）

| 功能       | max_tokens | thinking | effort | 常量/调用处                                            |
| ---------- | ---------- | -------- | ------ | ------------------------------------------------------ |
| 生成问题   | 2048       | 开       | low    | `TOKEN_LIMITS["generate_questions"]`，`routers/ai.py`  |
| 追问       | 512        | **关**   | -      | `TOKEN_LIMITS["follow_up"]`，`routers/ai.py`           |
| 洞察总结   | 3072       | 开       | high   | `TOKEN_LIMITS["summarize"]`，`routers/ai.py`           |
| 回响       | 3072       | 开       | high   | `TOKEN_LIMITS["echo"]`，`routers/echo.py`              |
| 关键词提取 | 256        | **关**   | -      | `TOKENS_KEYWORDS`，`routers/echo.py`（**不纳入调配**） |
| 用户画像   | 3072       | 开       | high   | `TOKEN_LIMITS["profile"]`，`routers/profile.py`        |
| 长记录概述 | 1536       | 开       | low    | `TOKENS_CONDENSE`，`ai/context.py`（**不纳入调配**）   |

⚠️ **五主功能 max_tokens 可被用户覆盖（设置页「AI 参数」调配器）**：

- 用户覆盖存 `preferences.max_tokens`，由 `client.py` 的 `resolve_max_tokens(key, prefs)` 解析（覆盖优先，钳制 256-8192，非法值回退默认）
- **改默认值要改 `TOKEN_LIMITS`**（`ai/client.py`），不要只改调用处的裸常量；调用处一律走 `resolve_max_tokens`
- 前端默认值由 `GET /api/ai/params` 下发（`TOKEN_LIMITS` 直出），改默认值**不需要**改前端

⚠️ **deepseek-v4-flash 思考模式机制**：`reasoning_content` 计入 max_tokens 预算；预算不足时 content 为空但**无报错**（表现为"AI 调用失败"）。低复杂度任务关思考，高价值任务给足预算。**调小谨慎，调大可放心。**

## 工序

### ① 读现状

- 读 `backend/ai/client.py` 的 `TOKENS_*` 常量 + `call_ai_with_retry` 签名
- 读调用处（上表）确认当前传参

### ② 改参数

- 五主功能默认值：改 `client.py` 的 `TOKEN_LIMITS`（`TOKEN_LIMITS[key] = 新值`），调用处无需动（已统一走 `resolve_max_tokens`）
- 关键词提取/长记录概述（不纳入调配）：改 `TOKENS_KEYWORDS` / `TOKENS_CONDENSE` 或调用处传参
- 思考开关 / effort：改调用处的 `disable_thinking=` / `reasoning_effort=` 传参
- ⚠️ 检查是否被用户覆盖：`preferences.max_tokens` 中的值优先级高于新默认值；改默认值后旧覆盖仍生效，需提示存量用户重置或同步迁移

### ③ 改字数上限（如有）→ 三处联动，缺一不可

| 层                    | 位置                                                                                                                                                             |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| prompt 指令（软约束） | 对应模板 `v3_generate.py` / `v3_analyze.py` / `v1_echo.py`                                                                                                       |
| 硬裁剪（输出后强制）  | `routers/ai.py`（mirror 200 / blind_spot 200 / thread 120）、`routers/echo.py`（connection 200）、`harness._normalize_thinker_quote`（quote 80 / connection 60） |
| 评估校验（质量分）    | `harness.py`：`length_in_range`（主问题 12-60 字）、`question_count_valid`（1-3 个）                                                                             |

只改一处会出现"prompt 要求 100 字、路由剪到 200、评估器判超长"的矛盾。

### ④ 自测

```bash
cd backend && python -m pytest -q
```

### ⑤ AI 冒烟（核对参数真实生效）

- 启动后端走一遍功能，看日志行：`[AI] → ... | max_tokens=2048 | json_object=True | thinking=on | effort=low`
- 确认无 reasoning 吃满导致的 content 为空

### ⑥ 提交

- `git add` 仅涉及文件；commit message：`feat: 调整 X 功能 max_tokens/字数上限`

## 验证清单

- [ ] 后端日志 `[AI]` 行参数符合预期（注意：有用户覆盖时显示的是覆盖值）
- [ ] 无"content 为空但无报错"（reasoning 吃满）
- [ ] pytest 全绿（含 `tests/test_ai_params.py` 的钳制/回退用例）
- [ ] AI 输出字数/数量在限内（冒烟全文核对）
- [ ] 如改 `TOKEN_LIMITS`：`/api/ai/params` 默认表已同步（无需改前端）
