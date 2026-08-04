# Skill: tune-ai-params — 调整 AI 调用参数的标准工序

> 适用：调 max_tokens / thinking（思考开关）/ reasoning_effort / 字数上限。
> 高频任务。**逐步执行，每步验证。**

## 定档对照表（当前现状，改前先看）

| 功能       | max_tokens | thinking | effort | 常量/调用处                            |
| ---------- | ---------- | -------- | ------ | -------------------------------------- |
| 生成问题   | 2048       | 开       | low    | `TOKENS_GENERATE`，`routers/ai.py`     |
| 追问       | 512        | **关**   | -      | `TOKENS_FOLLOW_UP`，`routers/ai.py`    |
| 洞察总结   | 3072       | 开       | high   | `TOKENS_SUMMARIZE`，`routers/ai.py`    |
| 回响       | 3072       | 开       | high   | `TOKENS_ECHO`，`routers/echo.py`       |
| 关键词提取 | 256        | **关**   | -      | `TOKENS_KEYWORDS`，`routers/echo.py`   |
| 用户画像   | 3072       | 开       | high   | `TOKENS_PROFILE`，`routers/profile.py` |
| 长记录概述 | 1536       | 开       | low    | `TOKENS_CONDENSE`，`ai/context.py`     |

⚠️ **deepseek-v4-flash 思考模式机制**：`reasoning_content` 计入 max_tokens 预算；预算不足时 content 为空但**无报错**（表现为"AI 调用失败"）。低复杂度任务关思考，高价值任务给足预算。**调小谨慎，调大可放心。**

## 工序

### ① 读现状

- 读 `backend/ai/client.py` 的 `TOKENS_*` 常量 + `call_ai_with_retry` 签名
- 读调用处（上表）确认当前传参

### ② 改参数

- 改 `client.py` 常量，或改调用处的 `max_tokens= / disable_thinking= / reasoning_effort=` 传参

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

- [ ] 后端日志 `[AI]` 行参数符合预期
- [ ] 无"content 为空但无报错"（reasoning 吃满）
- [ ] pytest 全绿
- [ ] AI 输出字数/数量在限内（冒烟全文核对）
