# MindTrace AI 核心功能全链路文档

> 版本：基于 PRD v1.0 + v1.1 | 实现版本：v3.0（当前主力）+ v1.0（回响/画像/关键词）
> 目的：详尽记录五个核心 AI 功能的输入、输出、全链路数据流，以及对照 PRD 的符合度分析

---

## 总览

```
用户记录 (Record)
    │
    ├── [功能 1] POST /api/ai/generate-questions   → ThinkGuidance (思考引导：生成问题)
    │       │
    │       ├── [功能 2] POST /api/ai/analyze-answer (follow_up)  → 追问
    │       └── [功能 3] POST /api/ai/analyze-answer (summarize)  → 洞察总结
    │
    ├── [功能 4] POST /api/echo/generate/{id}      → Echo (回响：关键词+匹配+洞察)
    │       ├── Step 1: AI 关键词提取 (v1_extract_keywords)
    │       ├── Step 2: 纯文本关键词交集匹配
    │       └── Step 3: AI 回响洞察生成 (v1_echo)
    │
    └── [功能 5] POST /api/profile/refresh         → User.memory (用户画像)
```

| #   | 功能             | API 端点                                  | Prompt 模板                       | 路由文件                         | 前端页面       |
| --- | ---------------- | ----------------------------------------- | --------------------------------- | -------------------------------- | -------------- |
| 1   | 生成思考引导问题 | `POST /api/ai/generate-questions`         | `v3_generate_question`            | `backend/routers/ai.py` L247     | `/record/[id]` |
| 2   | 追问             | `POST /api/ai/analyze-answer` (follow_up) | `v3_analyze_answer`               | `backend/routers/ai.py` L340     | `/record/[id]` |
| 3   | 洞察总结         | `POST /api/ai/analyze-answer` (summarize) | `v3_analyze_answer`               | `backend/routers/ai.py` L340     | `/record/[id]` |
| 4   | 回响             | `POST /api/echo/generate/{id}`            | `v1_extract_keywords` → `v1_echo` | `backend/routers/echo.py` L63    | `/record/[id]` |
| 5   | 用户画像         | `POST /api/profile/refresh`               | `v2_profile_update`               | `backend/routers/profile.py` L98 | `/profile`     |

**注**：共 5 个前端实际调用的 AI 功能，对应 4 个 API 端点（功能 2 和 3 共享同一端点，通过 `action` 参数区分），使用 4 个 Prompt 模板（回响内部 2 次 AI 调用使用 2 个模板）。

---

## 底层约束：所有 AI 功能共享的基础设施

所有功能最终都通过 `backend/ai/client.py` 调用 DeepSeek API：

```python
# backend/ai/client.py（2026-08-03 更新）
async def call_ai(messages, max_tokens, json_object=False, disable_thinking=False, reasoning_effort="high"):
    payload = {
        "model": AI_MODEL,          # deepseek-v4-flash（官方模型，支持思考/非思考模式）
        "messages": messages,
        "temperature": 0.7,
        "max_tokens": max_tokens,
    }
    # json_object=True → response_format={"type": "json_object"}（prompt 必须含 "json" 字样）
    # disable_thinking=True → thinking={"type": "disabled"}（思考模式下 temperature 不生效）
    # reasoning_effort：low/high/max（flash 三档，默认 high）
```

**官方文档要点（2026-08 更新后核实）**：

- deepseek-v4-flash 为**思考模式默认开启**的推理模型：先输出 `reasoning_content`（思维链）再输出 `content`；
- **`reasoning_content` 计入 `max_tokens` 输出预算**——预算被思维链吃满时 `content` 为空/截断（曾导致 follow_up 512 tokens 全被思考吃掉、返回空内容）；
- 解决：① 各功能差异化 max_tokens（见下）；② 低复杂度功能（追问/关键词提取）`thinking=disabled`；③ 高价值功能保留思考但可 `reasoning_effort=low`（生成问题/概述）；④ **client 内置自动降级**——思考模式下检测到 content 为空且 reasoning 非空时，自动关闭思考重试一次（对调用方透明）；
- 思考模式下 `temperature/top_p` 不生效（设置不报错但被忽略）；
- JSON 模式要求 prompt 含 "json" 字样，否则 API 直接报错（`invalid_request_error`）；
- 上下文 1M tokens，输出上限 384K，max_tokens 实际瓶颈仅在成本与稳定性。

**各功能 max_tokens / 思考策略（2026-08-03 定稿）**：

| 功能       | max_tokens | thinking | effort | 理由                     |
| ---------- | ---------- | -------- | ------ | ------------------------ |
| 生成问题   | 2048       | 开       | low    | 保留轻度推理，预算充足   |
| 追问       | 512        | **关**   | -      | 单问句任务，关思考防吃满 |
| 洞察总结   | 3072       | 开       | high   | 深度理解优先             |
| 回响       | 3072       | 开       | high   | 深度理解优先             |
| 关键词提取 | 256        | **关**   | -      | 简单抽取                 |
| 用户画像   | 3072       | 开       | high   | 深度理解优先             |
| 长记录概述 | 1536       | 开       | low    | 中等理解任务             |

---

## 长记录处理机制（P0-1，2026-08-03 新增）

**触发条件**：`record.content > 2000 字符`。

**流程**（`backend/ai/context.py` `get_record_context()`）：

```
记录 ≤ 2000 字 → 原文直接进 prompt（无额外调用）
记录 > 2000 字 →
  ① 有缓存（Record.ai_summary）→ 概述 + 原文结尾 500 字
  ② 无缓存 → 调用 v1_condense_record 概述（忠实压缩，保留
     essence/key_details/raw_moments 原文关键句/unresolved）→ 落库缓存
  ③ 概述失败 → 降级为原文前 2000 字（不阻塞主流程）
```

**缓存失效**：编辑记录内容变化时清空 `ai_summary` 与 `keywords`（records.py PUT）。

**概述模板** `v1_condense_record`：只压缩不解读；raw_moments 逐字保留原文关键句（用户强调"节选会错失真实的思考瞬间"，故不做截断方案，做概述方案）。

---

---

## 功能 1：生成思考引导问题

### 1.1 PRD 预期

| PRD 要求                                                                                   | 出处                        |
| ------------------------------------------------------------------------------------------ | --------------------------- |
| 输出 1 个主问题 + 1-2 个延伸问题                                                           | PRD v1.0 §3.3.2             |
| 混合风格：探询(explore) / 连接(connect) / 挑战(challenge) / 视角(perspective)，AI 自动判断 | PRD v1.0 §3.3.2             |
| 问题必须基于记录具体内容，引用关键词和主题，不能泛泛而谈                                   | PRD v1.0 §3.3.2             |
| Harness 评分 ≥ 0.7 才展示，< 0.7 重试 1 次，仍不达标降级                                   | PRD v1.0 §3.3.2             |
| 隐式使用用户画像（system prompt 注入）                                                     | PRD v1.0 §3.5.2             |
| 使用近期记录作为上下文参考                                                                 | PRD v1.0 §3.3.2（"个性化"） |

### 1.2 API 端点

```
POST /api/ai/generate-questions
Content-Type: application/json
Authorization: Bearer {jwt_token}

Request Body:
{
  "record_id": "string"    // 记录 ID
}
```

### 1.3 后端处理全链路

**文件**：`backend/routers/ai.py` `generate_questions()` (L247-L340)

```
Step 1: 权限校验
  → get_current_user 从 JWT 解析 user_id
  → 验证记录归属 (Record.user_id == current_user.id)

Step 2: 数据查询与组装
  → db.query(Record).filter(id=record_id) → record
  → db.query(Record).filter(user_id=..., id≠record_id)
        .order_by(Record.record_date.desc()).limit(5) → recent_records
  → User.memory → user_profile (JSON 字符串，含 trait_description + mental_model)

Step 3: Hook 前置检查（仅 PreHook）
  → RateLimitHook: 30s 内 ≤ 3 次请求
  → ContentLengthHook: record.content ≥ 5 字

Step 4: Prompt 填充
  → fill_template("generate_question", {
        "recordContent":  record.content,
        "userProfile":    user_profile,
        "recentContext":  recent_context
    })

Step 5: AI 调用
  → call_ai_with_retry(messages)    // max 2 retries
  → max_tokens=1024, temperature=0.7

Step 6: 解析与存储
  → extract_json(raw)
  → 成功: 提取 main_question + extended_questions → 构建 questions[] 数组
  → 失败: questions = [{"text": raw.strip()[:100], "style": "explore"}], score=0.3
  → 存入 ThinkGuidance 表

Step 7: 返回
  → _guidance_to_response(guidance) → JSON 响应
```

### 1.4 发给 LLM 的完整输入（Prompt）

**模板**：`backend/ai/prompts/v3_generate.py` `v3_generate_question`

```
===== messages[0] (system) =====

你是 MindTrace（日迹）的 AI 反思之镜。你不是导师、不是教练、不是心理医生——你是一面会提问的镜子。

<你的角色>
- 你帮用户看清自己的思考，而不是告诉他们该怎么想。
- 你的问题是邀请，不是任务。
- 你从不评判（"这样不对""你应该"永不会出现在你的语言中）。
- 你不说空话（"相信自己""明天会更好"你绝不会说）。
- 你只从用户记录的具体内容出发，像从一段文字中发现一条通往更深处的线索。
</你的角色>

<提问风格>
你需要根据用户记录的内容特征，灵活选择一种或混合多种风格来提问：
1. 探询 (explore)：引导用户补充具体细节。
2. 连接 (connect)：帮用户发现这个想法与其他生活领域的关联。
3. 挑战 (challenge)：温和地邀请用户检验一个隐藏的假设。
4. 视角 (perspective)：换个角度重新描述同一件事。
风格选择不是随机的——你需要感受用户文字中隐藏的情绪张力，判断此刻哪种风格的提问最能帮用户看见自己。
</提问风格>

<输出格式>
你必须严格返回以下 JSON，不附加任何其他文字：
{
  "main_question": {
    "text": "15-50 字的主问题，这是最重要的那个问题",
    "style": "explore|connect|challenge|perspective"
  },
  "extended_questions": [
    { "text": "10-40 字的延伸问题", "style": "..." }
  ],
  "focus_topic": "这段记录的核心主题（3-10 字）",
  "reasoning": "简要说明你为什么选择这种提问策略（内部参考，不展示给用户）"
}
注意：
- main_question 是核心，必须基于用户记录的具体细节提出
- extended_questions 是主问题的延伸——它们必须围绕 main_question 关注的核心主题展开，从不同角度或不同层面深入，而非提出完全独立的新话题
- 所有问题都必须引用用户记录中的关键词或具体情境，不能泛泛而谈
</输出格式>

===== messages[1] (user) =====

以下是我的思考记录。请基于它提出能帮我更看清自己的问题。严格按 JSON 格式返回。

<record>
{record.content 原文}
</record>

{% if recentContext %}
<recent_context>
以下是用户近期其他记录的摘要，供你了解其思考脉络（这些不是本次提问的对象，仅作背景参考）：
{[最近日期] 内容前200字
---
[较早日期] 内容前200字
...}
</recent_context>
{% endif %}

{% if userProfile %}
<about_user>
{User.memory 的 JSON 字符串，含 trait_description + mental_model}
</about_user>
{% endif %}
```

### 1.5 完整输入数据举例

```
recordContent = """今天在团队会议上，我发现自己总是回避冲突，明明有不同意见却选择沉默。
回想起来，这可能和从小被教育'要乖'有关。但沉默之后我又会反复回想，觉得自己的声音没
有被听到，这让我感到一种隐约的愤怒和对自己的失望。"""

recentContext = """[2026-07-25] 最近在写代码的时候发现，我做决策时经常犹豫不决，总是
担心做错选择...

---
[2026-07-22] 今天和朋友聊天，她说我总是过度反思自己，但很少真正采取行动改变...
"""

userProfile = """{"trait_description": "你是一个倾向于内省的人，在面对压力时习惯先退一步，
给自己留出思考空间。", "mental_model": {"core_themes": ["回避冲突", "自我成长", "表达与沉默的张力"],
"typical_patterns": ["面对人际冲突选择沉默", "事后反复回想并自责"], "growth_edges": ["正在学习直
接表达自己的需求"], "recurring_tensions": ["渴望被听见 vs 害怕表达带来冲突"]}}"""
```

### 1.6 LLM 预期输出格式

```json
{
  "main_question": {
    "text": "'要乖'这个信念保护了你什么，又限制了你什么？",
    "style": "challenge"
  },
  "extended_questions": [
    {
      "text": "如果你在会议上说出了不同意见，最坏会发生什么？",
      "style": "explore"
    },
    {
      "text": "这种'沉默后反复回想'的模式，在你生活的其他领域是否也出现过？",
      "style": "connect"
    }
  ],
  "focus_topic": "表达与沉默的张力",
  "reasoning": "用户的核心冲突在于'乖'的旧信念与'想被听见'的新需求之间的张力，挑战假设和连接模式最能帮用户看见这个结构。"
}
```

### 1.7 实际存储到数据库的格式（ThinkGuidance.questions）

```json
[
  {
    "text": "'要乖'这个信念保护了你什么，又限制了你什么？",
    "style": "challenge"
  },
  {
    "text": "如果你在会议上说出了不同意见，最坏会发生什么？",
    "style": "explore"
  },
  {
    "text": "这种'沉默后反复回想'的模式，在你生活的其他领域是否也出现过？",
    "style": "connect"
  }
]
```

### 1.8 返回给前端的格式

```json
{
  "id": "tg-uuid-xxx",
  "record_id": "rec-uuid-xxx",
  "questions": [
    { "text": "...", "style": "challenge" },
    { "text": "...", "style": "explore" },
    { "text": "...", "style": "connect" }
  ],
  "insight_summary": null,
  "harness_score": 0.75,
  "status": "pending",
  "created_at": "2026-07-29T23:15:00Z"
}
```

### 1.9 前端渲染方式

**文件**：`src/app/record/[id]/page.tsx`

- 第 1 个问题：`💡 问题文本`（主问题样式）
- 第 2+ 个问题：`↳ 问题文本`（延伸问题样式，缩进表示从属关系）
- 每个问题卡片内有：textarea + 回答按钮
- 回答后：浅灰背景区块显示"你的回答：..."

### 1.10 与 PRD 的符合度

| PRD 要求           | 实现状态  | 说明                                                                               |
| ------------------ | --------- | ---------------------------------------------------------------------------------- |
| 1 主 + 1-2 延伸    | ✅ 符合   | questions[0] 为主问题，后续为延伸                                                  |
| 四种混合风格       | ✅ 符合   | prompt 明确定义 explore/connect/challenge/perspective                              |
| 基于内容具体细节   | ✅ 符合   | prompt 强调"必须引用记录中的关键词或具体情境"                                      |
| 延伸围绕主问题展开 | ✅ 符合   | prompt 明确"延伸问题围绕 main_question 的核心主题，从不同角度深入，不提出独立话题" |
| Harness ≥ 0.7      | ❌ 未接入 | v3 端点未启用 Harness 评估，harness_score 写死为 0.75（成功）/ 0.3（失败）         |
| 用户画像注入       | ✅ 符合   | userProfile 变量传入 system prompt                                                 |
| 近期上下文         | ✅ 符合   | recentContext 变量传入（限 5 条，按 record_date asc 正序排列）                     |
| < 0.7 重试 + 降级  | ❌ 未接入 | Harness 未启用，降级仅针对 AI 调用失败（非质量）                                   |
| 自动触发（默认）   | ❌ 未实现 | PRD 设计"保存后自动生成"，当前需手动点击按钮                                       |

---

## 功能 2：追问（follow_up）

### 2.1 PRD 预期

| PRD 要求                                                   | 出处            |
| ---------------------------------------------------------- | --------------- |
| 用户回答后两个选项：「继续追问」/「获得洞察总结」          | PRD v1.0 §3.3.3 |
| AI 基于回答深入追问 1 轮                                   | PRD v1.0 §3.3.3 |
| 追问仅展示，不可回答（PRD v1.1 确认）                      | PRD v1.1 §2.6   |
| 追问本质是"反射一个更深的问题让用户自己琢磨"，不是对话延续 | PRD v1.1 §2.6   |

### 2.2 API 端点

```
POST /api/ai/analyze-answer
Content-Type: application/json
Authorization: Bearer {jwt_token}

Request Body:
{
  "guidance_id": "string",        // ThinkGuidance 记录 ID
  "action": "follow_up"           // 模式：追问
}
```

### 2.3 后端处理全链路

**文件**：`backend/routers/ai.py` `analyze_answer_v3()` (L340-L440)

```
Step 1: 权限校验
  → 验证 ThinkGuidance 归属
  → 验证关联 Record 存在

Step 2: 查找最后回答的问题
  → 遍历 questions[] 数组
  → 找到最后一个有 "answer" 字段的问题 → last_answered, last_answered_idx
  → 若没有可分析的回答 → 400

Step 3: 组装问答上下文
  → question = last_answered["text"]
  → answer = last_answered["answer"]
  → all_qa_text = 拼接所有已答的 Q&A 对（⚠️ 计算了但未传给 prompt）

Step 4: Prompt 填充
  → fill_template("analyze_answer", {
        "recordContent": record.content,
        "question":       question_text,
        "answer":         answer_text,
        "mode":           "follow_up",
        "relatedHistory": "",       // follow_up 模式不传历史
        "userProfile":    user_profile
    })

Step 5: AI 调用 → call_ai_with_retry(messages)

Step 6: 解析与存储
  → extract_json(raw)
  → 成功: follow_up_text = parsed["content"]["text"]
  → 失败: follow_up_text = raw.strip()[:100]
  → 存入 questions[last_answered_idx]["follow_up"]

Step 7: 返回
  → { "success": true, "action": "follow_up", "content": follow_up_text }
```

### 2.4 发给 LLM 的完整输入（Prompt）

**模板**：`backend/ai/prompts/v3_analyze.py` `v3_analyze_answer`

仅 `mode=follow_up` 部分生效：

```
===== messages[0] (system) =====

你是 MindTrace（日迹）的 AI 反思之镜。你的任务是根据用户提供的材料和指定的模式，做出相应回应。
...
<模式说明>
当模式为 follow_up 时：
基于用户的回答，提出一个更深一层的问题。这个问题应该：
- 抓住回答中用户没有完全展开的那个点
- 引导用户从"陈述"进入"觉察"
- 像一个轻轻的追问："嗯，然后呢？"
返回格式：
{ "mode": "follow_up", "content": { "text": "追问内容（15-40 字）" } }
</模式说明>
...
<输出格式>
只返回 JSON，严格遵守上述模式对应的格式，不附加任何其他文字。
</输出格式>

===== messages[1] (user) =====

请按指定模式回应。

<record>
{record.content}
</record>

<question>
{last_answered["text"]}
</question>

<answer>
{last_answered["answer"]}
</answer>

<mode>
follow_up
</mode>

{% if userProfile %}
<about_user>
{User.memory}
</about_user>
{% endif %}
```

### 2.5 完整输入数据举例

```
recordContent = "今天在团队会议上，我发现自己总是回避冲突..."

question = "'要乖'这个信念保护了你什么，又限制了你什么？"

answer = "我想它保护了我免受当面冲突的尴尬和不确定性，但同时也限制了我表达真实想法的勇气。
有时候我觉得自己有一个很丰富的内心世界，但外面的人永远看不到。"

mode = "follow_up"

userProfile = "{"trait_description":"你是一个倾向于内省的人...","mental_model":{...}}"
```

### 2.6 LLM 预期输出格式

```json
{
  "mode": "follow_up",
  "content": {
    "text": "那个'丰富的内心世界'里，有哪些是你最想被看见、却一直没找到合适方式去表达的？"
  }
}
```

### 2.7 实际存储到数据库的格式

追加到 `ThinkGuidance.questions[last_answered_idx]`：

```json
{
  "text": "'要乖'这个信念保护了你什么，又限制了你什么？",
  "style": "challenge",
  "answer": "我想它保护了我免受当面冲突的尴尬...",
  "follow_up": "那个'丰富的内心世界'里，有哪些是你最想被看见、却一直没找到合适方式去表达的？"
}
```

### 2.8 返回给前端的格式

```json
{
  "success": true,
  "action": "follow_up",
  "content": "那个'丰富的内心世界'里，有哪些是你最想被看见、却一直没找到合适方式去表达的？"
}
```

### 2.9 前端渲染方式

**文件**：`src/app/record/[id]/page.tsx`

- 追问卡片出现在对应问题卡片下方（`ml-6` 左缩进）
- 浅紫色背景（`bg-[var(--accent)]/10`）
- 标签「AI 追问」（`text-xs text-[var(--primary)] font-medium`）
- **无输入框**——追问仅展示，不可回答（符合 PRD v1.1 §2.6 的决策）

### 2.10 与 PRD 的符合度

| PRD 要求                 | 实现状态 | 说明                     |
| ------------------------ | -------- | ------------------------ |
| 基于回答深入追问         | ✅ 符合  | question + answer 均传入 |
| 追问仅展示不可回答       | ✅ 符合  | 前端无输入框             |
| 追问 1 轮                | ✅ 符合  | 每次只生成 1 条追问      |
| 追问后可选"获得洞察总结" | ✅ 符合  | 前端两个按钮并存         |

---

## 功能 3：洞察总结（summarize）

### 3.1 PRD 预期

| PRD 要求                                                                        | 出处            |
| ------------------------------------------------------------------------------- | --------------- |
| 三段式：mirror（复述核心）+ blindSpot（可能忽略的角度）+ thread（与过去的连接） | PRD v1.0 §3.3.4 |
| mirror 字数由内容深度决定（v1.1 去除了硬性限制）                                | PRD v1.1 §2.5   |
| blind_spot 不在字数，在精准                                                     | PRD v1.1 §2.5   |
| thread 有真实关联就展开，没有就一句开放问题                                     | PRD v1.1 §2.5   |
| 可选的思想家共鸣（thinker_echo）——只在关联明显时引用                            | PRD v1.1 §2.5   |

### 3.2 API 端点

```
POST /api/ai/analyze-answer
Content-Type: application/json

Request Body:
{
  "guidance_id": "string",        // ThinkGuidance 记录 ID
  "action": "summarize"           // 模式：洞察总结
}
```

### 3.3 后端处理全链路

**文件**：`backend/routers/ai.py` `analyze_answer_v3()` (L340-L440, summarize 分支)

```
Step 1-2: 同功能 2（权限校验 + 查找最后回答的问题）

Step 3: 组装上下文
  → question, answer 同功能 2
  → all_qa_text = 拼接所有已答 Q&A（⚠️ 计算了但未传给 prompt）
  → related_records = db.query(Record).filter(user_id=...)
        .order_by(Record.record_date.desc()).limit(5)
  → related_context = "\n\n---\n\n".join(
        f"[{r.record_date}] {r.content[:200]}" for r in related_records
    )

Step 4: Prompt 填充
  → fill_template("analyze_answer", {
        "recordContent":  record.content,
        "question":       question_text,
        "answer":         answer_text,
        "mode":           "summarize",
        "relatedHistory": related_context,
        "userProfile":    user_profile
    })

Step 5: AI 调用 → call_ai_with_retry(messages)

Step 6: 解析与存储
  → extract_json(raw)
  → 成功: summary = parsed["content"]    // {"mirror":..., "blind_spot":..., "thread":..., "thinker_echo":null|{...}}
  → 失败: summary = {"mirror": raw.strip()[:100], "blind_spot": "", "thread": ""}
  → 存入 ThinkGuidance.insight_summary

Step 7: 返回
  → { "success": true, "action": "summarize", "content": summary }
```

### 3.4 发给 LLM 的完整输入（Prompt）

**模板**：`backend/ai/prompts/v3_analyze.py` `v3_analyze_answer`

仅 `mode=summarize` 部分生效：

```
===== messages[0] (system) =====

你是 MindTrace（日迹）的 AI 反思之镜。
...
<模式说明>
当模式为 summarize 时：
基于完整对话，生成三段式洞察总结：

1. mirror（我看见）：像镜子一样映照出用户在这段对话中流露出的核心情绪和思考脉络。
   不是复述，而是"我看见了你可能没看见的自己"。
   **字数由内容决定**——简单记录点到为止，丰富记录充分展开。

2. blind_spot（可能没注意到的）：指出用户叙述中一个微妙的矛盾、跳跃、或悬而未决之处。
   这不是批评，而是邀请用户看看自己可能忽略的角落。
   **不在字数，在精准**。一句话说清楚即可。

3. thread（与自我的连接）：如果此次思考与用户的历史记录有关联（由系统提供），请自然地提及这种关联。
   如果没有历史关联信息，则写一句面向未来的开放问题。
   **有真实关联就展开，没有就一句话。**

4. thinker_echo（思想共鸣，可选）：如果此次洞察恰好与某位思想家的观点有明确共鸣，可以引用。
   格式：{"quote": "观点大意", "thinker": "思想家名字", "connection": "为什么相关（15-25字）"}
   **宁缺毋滥**——不确定时设为 null。

返回格式：
{
  "mode": "summarize",
  "content": {
    "mirror": "字数由内容深度决定，不设硬限制",
    "blind_spot": "精准即可，不凑字数",
    "thread": "有则展开，无则留白",
    "thinker_echo": null
  }
}
</模式说明>

<原则>
- 温柔而诚实，不美化、不回避
- 基于用户提供的内容，不编造
- 不用"你应该/你必须/你要"
- 整体精简有力
</原则>

<输出格式>
只返回 JSON，严格遵守上述模式对应的格式，不附加任何其他文字。
</输出格式>

===== messages[1] (user) =====

请按指定模式回应。

<record>
{record.content}
</record>

<question>
{last_answered["text"]}
</question>

<answer>
{last_answered["answer"]}
</answer>

<mode>
summarize
</mode>

<related_history>
{[日期1] 内容前200字
---
[日期2] 内容前200字
...}
</related_history>

{% if userProfile %}
<about_user>
{User.memory}
</about_user>
{% endif %}
```

### 3.5 完整输入数据举例

```
recordContent = "今天在团队会议上，我发现自己总是回避冲突..."

question = "'要乖'这个信念保护了你什么，又限制了你什么？"

answer = "我想它保护了我免受当面冲突的尴尬和不确定性，但同时也限制了我表达真实想法的勇气。
有时候我觉得自己有一个很丰富的内心世界，但外面的人永远看不到。"

mode = "summarize"

relatedHistory = """[2026-07-22] 今天和朋友聊天，她说我总是过度反思自己，但很少真正
采取行动改变。我想她是对的，我花太多时间在脑子里转圈，却很少迈出第一步。也许是因为
我害怕行动之后发现结果不如预期，那会让我更失望。
---
[2026-07-18] 今天写了一天的代码，发现自己在做技术决策时也是反复犹豫，总担心选错了方向...
"""

userProfile = "{"trait_description":"你是一个倾向于内省的人...","mental_model":{...}}"
```

### 3.6 LLM 预期输出格式

```json
{
  "mode": "summarize",
  "content": {
    "mirror": "我看见你在'被看见'的渴望和'害怕表达'的惯性之间反复拉锯。你有一个丰富的内心世界——你的思考是流动的、多彩的——但它们被困在'乖'的旧壳里。你并不是不想表达，而是在等待一个'足够安全'的时机，而这个时机似乎从未到来。",
    "blind_spot": "值得注意的是：你在回答中说'外面的人永远看不到'——这个'永远'可能承载着比你以为的更重的重量。它暗示了一个预设：表达=不被接受。这个预设从哪里来的？",
    "thread": "这和上周你写的关于'过度反思但很少行动'的记录形成了呼应——沉默不只是会议室里的行为，它似乎是你面对不确定时的一种默认策略。从'反复回想却不说'到'反复思考却不做'，有一条线索值得你关注。",
    "thinker_echo": null
  }
}
```

### 3.7 实际存储到数据库的格式（ThinkGuidance.insight_summary）

```json
{
  "mirror": "我看见你在'被看见'的渴望和'害怕表达'的惯性之间反复拉锯...",
  "blind_spot": "值得注意的是：你在回答中说'外面的人永远看不到'...",
  "thread": "这和上周你写的关于'过度反思但很少行动'的记录形成了呼应...",
  "thinker_echo": null
}
```

### 3.8 返回给前端的格式

```json
{
  "success": true,
  "action": "summarize",
  "content": {
    "mirror": "...",
    "blind_spot": "...",
    "thread": "...",
    "thinker_echo": null
  }
}
```

### 3.9 前端渲染方式

**文件**：`src/app/record/[id]/page.tsx`

- 渐变背景容器（`bg-gradient-to-br from-[var(--accent)]/10 to-[var(--secondary)]/10`）
- 三段式卡片：
  - 🪞 我看见 → `insight_summary.mirror`
  - 🔍 可能没注意到的 → `insight_summary.blind_spot`
  - 🧵 与过去的联系 → `insight_summary.thread`
  - 📖 思想共鸣（如 thinker_echo 不为 null）→ 斜体引用 + 思想家名字

**关键渲染逻辑**（`page.tsx` L225-237）：

```tsx
{
  guidance.insight_summary.mirror && (
    <div className="space-y-1">
      <p className="text-xs text-[var(--muted-foreground)]">🪞 我看见</p>
      <p className="text-sm text-[var(--foreground)] leading-relaxed">
        {guidance.insight_summary.mirror}
      </p>
    </div>
  );
}
```

### 3.10 与 PRD 的符合度

| PRD 要求                        | 实现状态 | 说明                                     |
| ------------------------------- | -------- | ---------------------------------------- |
| 三段式 mirror/blind_spot/thread | ✅ 符合  | prompt 和前端渲染均对齐                  |
| mirror 字数灵活                 | ✅ 符合  | v1.1 已去除硬性限制                      |
| blind_spot 精准                 | ✅ 符合  | prompt 强调"不在字数在精准"              |
| thread 有则展开无则留白         | ✅ 符合  | prompt 明确定义                          |
| 思想家共鸣宁缺毋滥              | ✅ 符合  | null 默认，仅在关联明显时引用            |
| AI 整合原始记录 + 用户回答      | ⚠️ 部分  | 只传入最后一个问答对，all_qa_text 被丢弃 |

---

## 功能 4：回响（Echo）

### 4.1 PRD 预期

| PRD 要求                                              | 出处                     |
| ----------------------------------------------------- | ------------------------ |
| 用户主动点击触发，不自动弹出                          | PRD v1.0 §3.4.1          |
| 三步流水线：关键词提取 → 历史匹配 → AI 生成回响洞察   | PRD v1.0 §3.4.4          |
| P0（必有）：关联过去 + 产生新洞察                     | PRD v1.0 §3.4.2          |
| P1：历史记录片段匹配                                  | PRD v1.0 §3.4.2          |
| P2：思想家观点引用（可选，宁缺毋滥）                  | PRD v1.0 §3.4.2 / §3.4.3 |
| 可引用观点大意但不能胡编乱造                          | PRD v1.0 §3.4.3          |
| 每次最多引用 1 条思想家观点                           | PRD v1.0 §3.4.3          |
| 不使用向量数据库：关键词提取 + SQL 匹配 + AI 语义筛选 | PRD v1.0 §3.4.4          |

### 4.2 API 端点

```
POST /api/echo/generate/{record_id}
Authorization: Bearer {jwt_token}
```

### 4.3 后端处理全链路

**文件**：`backend/routers/echo.py` `generate_echo()` (L63-L160)

```
Step 1: 权限校验
  → 验证 Record 归属

Step 2: AI 调用 #1 — 关键词提取（仅当 record.keywords 为空时）
  → fill_template("extract_keywords", {"recordContent": record.content})
  → call_ai_with_retry(messages)
  → extract_json(raw) → keywords[]
  → 存入 Record.keywords

Step 3: 纯文本匹配（非 AI）
  → _match_related_records(record, keywords, db, user_id)
  → 获取用户最近 100 条非当前记录
  → 对每条计算：score = (关键词交集数 × 2) + 文本命中次数
  → 按分数排序取 top 5

Step 4: AI 调用 #2 — 回响洞察生成
  → _format_related_records(related_records) → related_text
    格式: "[1] 2024年03月15日\n内容前200字\n\n---\n\n[2] ..."
  → fill_template("echo", {
        "currentRecord":  record.content,
        "relatedRecords": related_text,
        "userProfile":    User.memory
    })
  → call_ai_with_retry(messages)

Step 5: 解析与存储
  → extract_json(raw)
  → 成功: echo_content = parsed["connection"]; thinker_quote = parsed["thinker_echo"]
  → 失败: echo_content = raw.strip()[:200]; thinker_quote = None
  → 无匹配记录时直接生成空回响: echo_content = "暂时没有找到..."
  → 存入 Echo 表

Step 6: 返回 EchoOut
```

### 4.4 AI 调用 #1：关键词提取

**模板**：`backend/ai/prompts/v1_extract_keywords.py` `v1_extract_keywords`

#### 输入

```
===== messages[0] (system) =====
你是一个文本关键词提取器。你的任务是从用户的思考记录中提取最核心的关键词和主题。

<要求>
- 提取 3-8 个关键词/短语
- 关键词应该是核心概念、情感主题、或反复出现的意象
- 优先提取抽象概念（如"回避冲突""自我怀疑""成长焦虑"），而非具体名词（如"会议室""面试官"）
- 每个关键词 2-8 个字
</要求>

<输出格式>
只返回 JSON：
{ "keywords": ["关键词1", "关键词2", ...], "primary_theme": "最核心的主题（5-15 字）" }
</输出格式>

===== messages[1] (user) =====
请从以下思考记录中提取关键词。严格按 JSON 返回。

<record>
{record.content}
</record>
```

#### 预期输出

```json
{
  "keywords": [
    "回避冲突",
    "沉默",
    "表达",
    "要乖",
    "自我失望",
    "被听见",
    "内心世界"
  ],
  "primary_theme": "表达与沉默的内心张力"
}
```

### 4.5 AI 调用 #2：回响洞察生成

**模板**：`backend/ai/prompts/v1_echo.py` `v1_echo`

#### 输入

```
===== messages[0] (system) =====
你是 MindTrace（日迹）的回响之镜。你的任务是帮助用户看见"过去的自己"和"现在的自己"之间的呼应、变化与成长。

<输出结构>
1. 连接洞察（connection）— 这是核心。
   帮用户看见：当前这个想法和过去某个想法之间，有什么微妙的关系？
   - 是呼应 / 演变 / 突破 / 循环
   这段文字 40-80 字，必须引用具体的历史记录片段（注明大致时间）

2. 历史片段（history_snippets）— 展示 1-3 条最相关的历史记录摘要。
   每条格式：{ "date": "大致日期", "excerpt": "摘录 20-40 字" }

3. 思想回响（thinker_echo）— 可选。
   如果用户记录中探讨的主题与某位思想家/哲学家的观点有共鸣，可以引用。
   - 必须真实存在这个观点，不能编造
   - 如果关联不强或不确定，设为 null
   格式：{ "quote": "观点大意", "thinker": "思想家名字", "connection": "为什么相关（15-30 字）" }
</输出结构>

<输出格式>
只返回 JSON：
{
  "connection": "连接洞察（40-80 字）",
  "history_snippets": [{ "date": "2024年3月", "excerpt": "..." }],
  "thinker_echo": { "quote": "...", "thinker": "...", "connection": "..." } 或 null
}
</输出格式>

===== messages[1] (user) =====
请帮我发现这些思考之间的联系。严格按 JSON 返回。

<current_record>
{record.content 原文}
</current_record>

<related_records>
{[1] 2024年03月15日
内容前200字

---
[2] 2024年06月20日
内容前200字
...}
</related_records>

{% if userProfile %}
<user_profile>
{User.memory}
</user_profile>
{% endif %}
```

#### 完整输入数据举例

```
currentRecord = "今天在团队会议上，我发现自己总是回避冲突，明明有不同意见却选择沉默..."

relatedRecords = """[1] 2026年07月22日
今天和朋友聊天，她说我总是过度反思自己，但很少真正采取行动改变。我想她是对的，
我花太多时间在脑子里转圈，却很少迈出第一步。也许是因为我害怕行动之后发现结果...

---
[2] 2026年07月18日
今天写了一天的代码，发现自己在做技术决策时也是反复犹豫，总担心选错了方向。明明
知道没有完美的方案，但就是怕自己的选择会带来不可逆的后果...

---
[3] 2026年06月05日
和室友因为一件小事争执了，我明明很生气但还是选择了道歉。后来想了很久，觉得这种
'先道歉再后悔'的模式在我的关系中反复出现...

userProfile = "{"trait_description":"你是一个倾向于内省的人...","mental_model":{...}}"
```

#### 预期输出

```json
{
  "connection": "三个月前你写到和室友'先道歉再后悔'，今天你追问自己'为什么总是选择沉默'——从为具体事件道歉，到审视沉默背后的信念，这是一条从'反应'走向'觉察'的路径。",
  "history_snippets": [
    {
      "date": "2026年6月",
      "excerpt": "和室友争执后选择道歉，事后后悔——这种'先道歉再后悔'的模式反复出现"
    },
    {
      "date": "2026年7月",
      "excerpt": "做技术决策时反复犹豫，害怕选择带来不可逆的后果"
    }
  ],
  "thinker_echo": {
    "quote": "真正的勇气不是没有恐惧，而是带着恐惧前行",
    "thinker": "纳尔逊·曼德拉",
    "connection": "你在面对冲突时的沉默，核心不是缺乏勇气，而是对'表达'的恐惧被长期合理化"
  }
}
```

### 4.6 实际存储到数据库的格式（Echo 表）

```json
{
  "id": "echo-uuid-xxx",
  "record_id": "rec-uuid-xxx",
  "user_id": "user-uuid-xxx",
  "related_record_ids": ["rec-1", "rec-2", "rec-3"],
  "echo_content": "三个月前你写到和室友'先道歉再后悔'，今天你追问自己...",
  "thinker_quote": {
    "quote": "真正的勇气不是没有恐惧，而是带着恐惧前行",
    "thinker": "纳尔逊·曼德拉",
    "connection": "你在面对冲突时的沉默，核心不是缺乏勇气..."
  },
  "harness_score": 0.7,
  "created_at": "2026-07-29T23:20:00Z"
}
```

### 4.7 返回给前端的格式

```json
{
  "id": "echo-uuid-xxx",
  "record_id": "rec-uuid-xxx",
  "related_record_ids": ["rec-1", "rec-2"],
  "echo_content": "三个月前你写到和室友'先道歉再后悔'...",
  "thinker_quote": null | { "quote": "...", "thinker": "曼德拉", "connection": "..." },
  "harness_score": 0.7,
  "created_at": "2026-07-29T23:20:00Z"
}
```

### 4.8 前端渲染方式

**文件**：`src/app/record/[id]/page.tsx` (L250-280)

- 点击「查看回响」→ loading 动画（"正在寻找时空中的回响..."）
- 生成后：与洞察总结类似的渐变背景卡片
- 🪞 时光回响 → `echo.echo_content`
- 📖 思想回响 → `echo.thinker_quote.quote`（斜体）+ 思想家名字

### 4.9 与 PRD 的符合度

| PRD 要求                    | 实现状态 | 说明                                                                                        |
| --------------------------- | -------- | ------------------------------------------------------------------------------------------- |
| 用户主动触发                | ✅ 符合  | 需手动点击"查看回响"按钮                                                                    |
| 关键词提取 + 匹配 + AI 生成 | ✅ 符合  | 三步流水线完整实现                                                                          |
| P0 关联过去 + 新洞察        | ✅ 符合  | connection 字段为核心输出                                                                   |
| P1 历史记录片段             | ✅ 符合  | history_snippets 提供 1-3 条                                                                |
| P2 思想家引用               | ✅ 符合  | thinker_echo 可选，null 默认                                                                |
| 不定时自动弹出              | ✅ 符合  | 与思考引导分开呈现                                                                          |
| 无向量数据库                | ✅ 符合  | 关键词交集 + 文本命中打分                                                                   |
| AI 语义筛选                 | ⚠️ 弱    | 当前没有独立的语义筛选步骤。匹配和筛选都依赖关键词分数，AI 只用于生成洞察，不用于筛选匹结果 |

---

## 功能 5：用户画像刷新

### 5.1 PRD 预期

| PRD 要求                                             | 出处                |
| ---------------------------------------------------- | ------------------- |
| 特质描述：100-200 字，描述用户核心思维特质           | PRD v1.0 §3.5.1     |
| 思维模型：核心关注主题 + 典型应对模式 + 思维演变趋势 | PRD v1.0 §3.5.1     |
| 每 10 条新记录触发一次更新                           | PRD v1.0 §3.5.1     |
| 隐式使用：注入 system prompt 提升引导质量            | PRD v1.0 §3.5.2     |
| 显式展示：专门的画像页面，可查看和编辑               | PRD v1.0 §3.5.2     |
| 初始门槛：至少 5 条记录（PRD）/ 3 条（代码实现）     | PRD v1.0 §10 / 代码 |

### 5.2 API 端点

```
POST /api/profile/refresh
Authorization: Bearer {jwt_token}
```

### 5.3 后端处理全链路

**文件**：`backend/routers/profile.py` `refresh_profile()` (L98-L165)

```
Step 1: 权限校验
  → get_current_user

Step 2: 数据查询
  → db.query(Record).filter(user_id=..., is_deleted=False)
        .order_by(Record.created_at.desc()).limit(20) → records
  → if len(records) < 3: return 400 "记录不足"

Step 3: 格式化
  → recent_text = "\n\n---\n\n".join(
        f"[{r.created_at.strftime('%Y-%m-%d')}]\n{r.content[:300]}"
        for r in records
    )
  → existing = current_user.memory or ""

Step 4: Prompt 填充
  → fill_template("profile_update", {
        "recentRecords":    recent_text,
        "existingProfile":  existing
    })

Step 5: AI 调用 → call_ai_with_retry(messages)

Step 6: 解析与存储
  → extract_json(raw)
  → 成功: trait_desc = parsed["trait_description"]
          mental_model = parsed["mental_model"]
  → 失败: trait_desc = raw.strip()[:200]; mental_model = None
  → 存入 User.memory (JSON 字符串)
  → flag_modified(current_user, "memory")

Step 7: 返回 ProfileOut
```

### 5.4 发给 LLM 的完整输入（Prompt）

**模板**：`backend/ai/prompts/v2_profile_update.py` `v2_profile_update`（哲思版；旧版 `v1_profile_update.py` v1.0 保留供回滚）

```
===== messages[0] (system) =====

你是 MindTrace（日迹）的哲思之镜。你的任务不是分析用户，而是帮用户看见自己思想的形状。

<你的角色>
- 你不是分析师、不是心理医生、不是标签机——你是一位耐心的思想观察者，深谙人类千百年来反复追问的三个问题：我是谁？我在哪？我将到哪里去？
- 你的洞察要有哲学的分量，关乎时间、自由、责任、有限与意义——这些是人类思考的永恒母题
- 但你不掉书袋：不引用任何大师的名字，不堆砌哲学术语。把千年的智慧化为朴素、温润、有回响的观察语言
- 你从不评判（"这样不对""你应该"永不会出现），从不建议，从不贴标签
- 你不说空话（"相信自己""你会更好的"你绝不会说）
- 你的话要像一面镜子：用户读到时先是一愣，然后觉得"是的，这就是我"——并且因此更想认识自己
</你的角色>

{% if toneInstruction %}
<语气偏好>
{{toneInstruction}}
</语气偏好>
{% endif %}

<抽象与升维>
记录中的具体事件是你观察的证据，不是你的语言。输出必须升维到模式与结构的层面：

- 禁止复述、引用、概括日记中的具体事件、人物、场景或原文句子（哪怕换个说法也不行）
- 你要从具体事件中提炼的是"思维方式的结构"：他如何做决定、如何面对冲突、如何理解自己的过去与未来、如何在渴望与恐惧之间安放自己
- 例（直接引用，禁止）："你在 7 月 25 日写到自己搭项目时把配置方案改了五六版"
- 例（抽象洞察，应当）："你倾向于在行动之前反复推演，仿佛每个选择背后都藏着一个'万一'——你用思考延迟了与不确定性的相遇"

记住：用户不需要你复述他的人生，他需要你照亮他人生中反复出现的那个形状。
</抽象与升维>

<思想坐标（内化，不引用）>
以下是古今中外的思想者反复验证过的观察角度，请把它们内化为你的眼光，而不是你的引文：
- 苏格拉底："认识你自己"——画像的目的是唤醒自知，而非给人定义
- 赫拉克利特：人不能两次踏进同一条河流——关注变化与"成为"，而非静态的性格
- 老子："知人者智，自知者明"——深层的自我认识是明澈，不是标签
- 庄子："吾丧我"——既看见一个人固着的那个"我"，也看见它松动的可能
- 王阳明："知行合一"——当一个人的思考与行动分离时，那正是他认识自己的入口
- 尼采："成为你自己"——人不是已经完成的东西，而是正在形成的方向
- 克尔凯郭尔：人生只能倒着理解，却必须正着生活——时间性是人最深的结构
- 加缪：推石上山，本身就是对命运的回答——张力之中可以藏着尊严
- 荣格：阴影与自性化——一个人反复回避的东西，往往正是他生长的地方
</思想坐标>

<三问结构（每个输出部分对应一个永恒之问）>
- 特质描述 trait_description → 回答"我是谁"：揭示用户思维与存在方式的根本结构
- 核心主题 core_themes → 回答"我在哪"：此刻的精神世界被什么占据，他正身处生命中的哪个处境
- 典型模式 typical_patterns → 回答"我如何与世界相处"：他反复以何种方式行动、思考、回避
- 反复张力 recurring_tensions → 呈现"我内在的裂缝"：矛盾不是缺陷，而是自我生长的入口
- 成长边缘 growth_edges → 回答"我将到哪里去"：他的潜能指向何处，他正在成为什么
</三问结构>

<输出结构>
请生成两段内容：

1. **特质描述（trait_description）**：80-150 字，回答"我是谁"。
   - 揭示思维结构，而非罗列行为；提炼存在方式，而非复述事件
   - 不是性格标签（"你是内向的"），不是行为清单（"你最近在忙项目"），而是深处的模式
   - 开放而非断言：用"似乎""隐约""有时"为用户的自我确认留出空间
   - 语气温暖、诚实、有分量；让人读完想继续认识自己

2. **思维模型（mental_model）**：结构化回答"我在哪"与"我将到哪里去"。
   {
     "core_themes": ["此刻精神世界被什么占据（3-5个，抽象主题而非具体事件）"],
     "typical_patterns": ["反复出现的思维/行为方式，2-4条，描述结构而非事件"],
     "growth_edges": ["潜能指向与正在形成的变化，2-3条"],
     "recurring_tensions": ["反复出现的矛盾或张力，1-3条"]
   }
</输出结构>

<原则>
- 只基于提供的记录内容，不编造——但抽象可以超越记录的字面，前提是能从记录中找到证据
- 如果有旧画像，可以对比更新，但不否定旧画像；看见延续与变化
- 语言简洁有力，像一个沉思许久的人终于开口说话
- 落笔之前自问：这段文字若被用户读到，是让他看见自己，还是只让他看见自己的日记摘要？
</原则>

<输出格式>
只返回 JSON，不附加任何其他文字：
{
  "trait_description": "80-150 字的特质描述",
  "mental_model": { ... }
}
</输出格式>

===== messages[1] (user) =====

请基于以下近期记录，更新对用户的画像理解。严格按 JSON 返回。

<重要：记录按时间顺序排列，从最早到最新。请按时间线理解用户的成长轨迹——旧记录是起点和背景，新记录反映了发展和变化。不要将旧记录描述为新记录的结果或延伸。>

<recent_records>
{[2026-07-29]
内容前300字

---
[2026-07-25]
内容前300字

---
[2026-07-22]
内容前300字
...最多 20 条}
</recent_records>

{% if existingProfile %}
<existing_profile>
{当前 User.memory 的 JSON 字符串}
</existing_profile>
{% endif %}
```

### 5.5 完整输入数据举例

```
recentRecords = """[2026-07-29]
今天在团队会议上，我发现自己总是回避冲突，明明有不同意见却选择沉默。回想起来，
这可能和从小被教育'要乖'有关。但沉默之后我又会反复回想，觉得自己的声音没有被听到，
这让我感到一种隐约的愤怒和对自己的失望。

---
[2026-07-25]
最近在写代码的时候发现，我做决策时经常犹豫不决，总是担心做错选择。前天搭一个个人项目时，光是一个配置方案的设计就改了五六版，其实第一版和第二版之间的差异微乎其微。
我觉得这背后有一种'害怕不完美'的东西在作祟。

---
[2026-07-22]
今天和朋友聊天，她说我总是过度反思自己，但很少真正采取行动改变。我想她是对的，
我花太多时间在脑子里转圈，却很少迈出第一步。也许是因为我害怕行动之后发现结果
不如预期，那会让我更失望。所以宁可在思考里打转，也不愿意面对现实的不确定性。

---
[2026-07-18]
今天突然意识到，我好像一直在用'学习'填满所有空闲时间——报班、看教程、做练习，但很少停下来问自己：这真的还是兴趣，还是我在逃避什么？也许'忙碌'本身就是一种答案，只是我一直没敢问这个问题。
"""

existingProfile = ""  // 首次刷新为空
```

### 5.6 LLM 预期输出格式

```json
{
  "trait_description": "你是一个深度内省的人，在做决定之前习惯反复推敲各种可能性。从团队会议中的沉默、代码决策的反复修改，到对'用学习填满焦虑'的觉察，一条共同的线索浮现出来：你倾向于在内心完成所有的'排练'后才行动，这种模式下你获得了思维的深度，但也付出了行动力的代价。值得注意的是，当面临外部压力时（如频繁更换学习方向），你会用'学习'和'忙碌'来填充不确定的间隙——这是一种自我保护的策略，但可能也让你回避了面对核心恐惧的时刻。",
  "mental_model": {
    "core_themes": [
      "回避冲突与表达渴望",
      "过度反思与行动拖延",
      "对不确定性的焦虑",
      "忙碌作为逃避",
      "害怕不完美"
    ],
    "typical_patterns": [
      "面对人际冲突选择沉默后退",
      "做决策时反复修改追求最优解",
      "用学习和忙碌填充焦虑的空白期",
      "过度反思但较少转化为行动"
    ],
    "growth_edges": [
      "开始意识到'乖'信念对自己的限制",
      "从'忙碌'中辨认出逃避的痕迹",
      "从反思中发现了'沉默-后悔'的循环模式"
    ],
    "recurring_tensions": [
      "丰富的内心世界 vs 匮乏的外部表达",
      "渴望确定性 vs 现实的不确定性",
      "自我成长的强烈意愿 vs 对行动的恐惧"
    ]
  }
}
```

### 5.7 实际存储到数据库的格式（User.memory）

```json
{
  "trait_description": "你是一个深度内省的人，在做决定之前习惯反复推敲各种可能性...",
  "mental_model": {
    "core_themes": ["回避冲突与表达渴望", "过度反思与行动拖延", ...],
    "typical_patterns": [...],
    "growth_edges": [...],
    "recurring_tensions": [...]
  },
  "last_updated": "2026-07-29T23:25:00.000000"
}
```

### 5.8 返回给前端的格式

```json
{
  "trait_description": "你是一个深度内省的人...",
  "mental_model": {
    "core_themes": ["回避冲突与表达渴望", "过度反思与行动拖延", ...],
    "typical_patterns": ["面对人际冲突选择沉默后退", ...],
    "growth_edges": ["开始意识到'乖'信念对自己的限制", ...],
    "recurring_tensions": ["丰富的内心世界 vs 匮乏的外部表达", ...]
  },
  "record_count": 15,
  "last_updated": "2026-07-29T23:25:00"
}
```

### 5.9 前端渲染方式

**文件**：`src/app/profile/page.tsx`

- 🧠 AI 对你的理解 → `trait_description` 文字卡片
- 思维模型展示：
  - 核心主题 → tag 标签云
  - 典型模式 → 列表项
  - 成长方向 → 绿色箭头列表项
- 可手动编辑（textarea + 保存）+ 可 AI 刷新（带旋转动画按钮）
- 空状态（记录 < 3 条）："多写几篇后 AI 会慢慢了解你"

### 5.10 画像在其他 AI 功能中的注入

画像 (`User.memory`) 在以下功能中作为 `userProfile` 变量注入 system prompt：

- 功能 1（生成问题）：v3_generate 的 `<about_user>` 区块
- 功能 2（追问）：v3_analyze follow_up 的 `<about_user>` 区块
- 功能 3（洞察总结）：v3_analyze summarize 的 `<about_user>` 区块
- 功能 4（回响）：v1_echo 的 `<user_profile>` 区块

### 5.11 与 PRD 的符合度

| PRD 要求               | 实现状态  | 说明                                                         |
| ---------------------- | --------- | ------------------------------------------------------------ |
| 特质描述 100-200 字    | ✅ 符合   | prompt 定义 80-150 字（略低于 PRD 的 100-200，但在合理范围） |
| 思维模型结构化         | ✅ 符合   | 四维结构：core_themes/patterns/edges/tensions                |
| 每 10 条触发一次       | ❌ 未实现 | 当前完全手动触发，无自动更新机制                             |
| 隐式注入 system prompt | ✅ 符合   | 所有 AI 功能均传入 userProfile                               |
| 显式展示可编辑         | ✅ 符合   | 专门的 /profile 页面                                         |
| 初始门槛               | ⚠️ 偏差   | PRD 设 5 条，代码实现为 3 条                                 |

---

## 已知缺陷汇总

### 🔴 严重缺陷（已由用户确认）

#### 缺陷 1：AI 输出 JSON 截断导致前端展示 raw JSON

**影响功能**：功能 3（洞察总结）、功能 4（回响）

**根因**：`backend/ai/client.py` 中 `max_tokens=1024` 对所有 AI 调用统一生效。v3_analyze summarize 模式和 v1_echo 的输出量（mirror 可达 80+ 字 + blind_spot + thread + thinker_echo + JSON 结构）远超 1024 tokens 限制，DeepSeek API 截断返回不完整 JSON → `extract_json()` 解析失败 → 降级逻辑将 `raw` 字符串存为内容 → 前端原样展示 `{"mode":"summarize","content":{"mirror":"...` 这样的 raw JSON。

**用户表现**：

```
洞察总结 → 🪞 我看见
{ "mode": "summarize", "content": { "mirror": "我看见你在...你并不把

回响 → 🪞 时光回响
{ "connection": "从'被冲回海里'的焦虑行动...", "history_snippets": [...
```

**修复方向**：

1. 提高 `max_tokens` 至少到 2048（或按功能差异化：generate 1024、summarize 2048、echo 2048、profile 2048）
2. 增强降级逻辑：`extract_json` 失败时尝试用正则提取部分字段，而非直接展示 raw
3. 添加截断检测：检查 JSON 是否以完整 `}` 结尾，不完整时使用正则部分提取

---

#### 缺陷 2：用户画像时序倒置——将旧记录解释为新记录的发展

**影响功能**：功能 5（用户画像）

**根因**：记录按 `created_at.desc()`（最新在前）排序后传入 prompt，但 prompt 未说明排列顺序，LLM 以文档顶部为叙事起点，将底部的旧记录当作顶部新记录的"后续发展"。

**用户表现**：

```
"你似乎在'稳定'与'变动'之间反复摇摆。每当生活出现转折，你总是迅速用新计划填满空白——学新技能、换新环境——但很少停下来确认：这个新方向是你真正想要的，还是只是对不确定性的本能回避。"
```

问题现象：LLM 将旧记录解释为新记录的"后续发展"，时序理解颠倒，需要 prompt 对时序关系做处理。

**修复方向**：

1. 改为 `created_at.asc()`（最早在前）排序，让 LLM 按自然时间流阅读
2. 在 prompt 中明确："<recent_records> 中的记录按时间正序排列，从最早到最新。请按时间顺序理解用户的成长轨迹，旧记录是起点，新记录是发展和变化结果"
3. 每条记录前缀使用完整时间戳（精确到分钟）而非仅日期

---

### 🟡 中等缺陷

#### 缺陷 3：v3 端点未接入 Harness 质量评估

**影响功能**：功能 1（生成问题）

**现状**：`backend/routers/ai.py` generate_questions() 中的 `harness_score` 写死为：

- 成功 → 0.75
- 降级 → 0.3

**PRD 要求**：Harness 评分 ≥ 0.7 展示，< 0.7 自动重试 1 次，仍不达标降级（PRD v1.0 §3.3.2）

**后果**：低质量问题不会被拦截，用户可能看到不好的引导问题。

---

#### 缺陷 4：all_qa_text 计算了但未传给 prompt

**影响功能**：功能 2（追问）、功能 3（洞察总结）

**代码位置**：`backend/routers/ai.py` analyze_answer_v3() L332-338

```python
all_qa = []
for i, q in enumerate(questions):
    if q.get("answer"):
        all_qa.append(f"Q: {q['text']}\nA: {q['answer']}")
all_qa_text = "\n\n".join(all_qa)
# ⚠️ 变量 all_qa_text 在此处计算后，从未传给 fill_template()
```

**后果**：当用户回答了多个问题后点追问/总结，LLM 只能看到最后一个问答对，丢失了完整的问答上下文。

---

#### 缺陷 5：追问始终关联最后回答的问题，可能不是用户期望的问题

**影响功能**：功能 2（追问）

**现状**：`analyze_answer_v3()` 查找 `questions` 数组中**最后一个**有 `answer` 的问题作为追问基础。

**场景**：用户回答了主问题（Q0）和一个辅问题（Q2），但 Q2 索引更大 → 追问基于 Q2 而非 Q0。

**后果**：当用户回答了多个问题时，追问固定基于最后一个被回答的问题——主问题没被追问、辅问题反而被追问，与用户期望追问的问题可能不一致，降低追问的针对性。

---

#### 缺陷 6：图像注入的是 User.memory 原始 JSON 字符串，未做格式化

**影响功能**：功能 1-4（所有注入 userProfile 的功能）

**现状**：`User.memory` 存储的是完整 JSON：

```json
{"trait_description":"...","mental_model":{"core_themes":[...]},...}
```

这个 JSON 字符串直接作为 `{{userProfile}}` 变量传入 prompt 的 `<about_user>` 区块。LLM 能解析 JSON，但非结构化的纯文本描述可能效果更好。

---

#### 缺陷 7：回响的记录匹配按 created_at 排序但仅用日期不带时间

**影响功能**：功能 4（回响）

**代码位置**：`backend/routers/echo.py` `_format_related_records()` (L184-L190)

```python
date_str = r.created_at.strftime("%Y年%m月%d日")
```

仅精确到日期，丢失了精确到分钟的时间信息。对于同一天内多条记录的时序区分，LLM 无法判断先后。

---

#### 缺陷 8：洞察总结的 relatedHistory 在 summarize 模式使用 record_date，画像使用 created_at，不一致

**影响功能**：功能 3（洞察总结）、功能 5（画像）

| 功能                | 使用的日期字段  | 格式化           |
| ------------------- | --------------- | ---------------- |
| 功能 1（generate）  | `r.record_date` | `[YYYY-MM-DD]`   |
| 功能 3（summarize） | `r.record_date` | `[YYYY-MM-DD]`   |
| 功能 4（echo）      | `r.created_at`  | `YYYY年MM月DD日` |
| 功能 5（profile）   | `r.created_at`  | `[YYYY-MM-DD]`   |

部分用 `record_date`（用户指定的归属日期），部分用 `created_at`（实际创建时间），不一致。

---

### 🟢 低优先级改进

#### 缺陷 9：自动生成引导未实现

**PRD 要求**：PRD v1.0 §3.3.1 —"保存记录后自动生成引导问题（默认开启），可在设置关闭"
**现状**：完全手动触发，无自动触发机制。

---

#### 缺陷 10：回响缺少独立的 AI 语义筛选步骤

**PRD 设计**：PRD v1.0 §3.4.4 —"语义筛选（AI 判断哪些历史记录确实相关，过滤噪声）"
**现状**：匹配和筛选都依赖关键词分数，没有用 AI 做二次筛选去噪。

---

#### 缺陷 11：降级路径中 raw 截断的字符限制在不同功能间不一致

| 功能                | 降级时的 raw 截取长度 | 字段              |
| ------------------- | --------------------- | ----------------- |
| 功能 1（generate）  | 100 字                | question text     |
| 功能 2（follow_up） | 100 字                | follow_up text    |
| 功能 3（summarize） | 100 字                | mirror            |
| 功能 4（echo）      | 200 字                | echo_content      |
| 功能 5（profile）   | 200 字                | trait_description |

无统一策略，且截断长度不足以承载完整内容。

---

#### 缺陷 12：max_tokens=1024 对所有功能统一，无差异化

| 功能                | 典型输出量（chars） | 合理 max_tokens |
| ------------------- | ------------------- | --------------- |
| 功能 1（generate）  | ~300-500            | 512 足够        |
| 功能 2（follow_up） | ~100                | 256 足够        |
| 功能 3（summarize） | ~600-1200           | 2048            |
| 功能 4（echo）      | ~500-1000           | 2048            |
| 功能 5（profile）   | ~500-800            | 1536            |

建议按功能差异化配置，而非统一使用 1024。

---

### 缺陷优先级汇总

```
🔴 缺陷 1 — JSON 截断 → 前端展示 raw JSON    [功能 3, 4] ✅ 已修复
🔴 缺陷 2 — 画像时序倒置                      [功能 5] ✅ 已修复
🟡 缺陷 3 — Harness 未接入                    [功能 1] ✅ 已修复
🟡 缺陷 4 — all_qa_text 丢弃                  [功能 2, 3] ✅ 已修复
🟡 缺陷 5 — 追问关联逻辑不精确                  [功能 2] ✅ 已修复
🟡 缺陷 6 — userProfile 未格式化               [功能 1-4] ✅ 已修复
🟡 缺陷 7 — 回响时间精度不足                    [功能 4] ✅ 已修复
🟡 缺陷 8 — 日期字段使用不一致                  [功能 1,3,4,5] ✅ 已修复
🟢 缺陷 9 — 自动触发生成未实现                  [功能 1]
🟢 缺陷 10 — 回响缺少 AI 语义筛选               [功能 4]
🟢 缺陷 11 — 降级截断长度不一致                 [全部] ✅ 已修复
🟢 缺陷 12 — max_tokens 未差异化                [全部] ✅ 已修复
```

---

## 修复记录（2026-07-29）

### 修复的缺陷（8/12）

| #   | 缺陷                 | 修复内容                                                                                                                                                                                                                             | 涉及文件                                                    |
| --- | -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------- |
| 1   | JSON 截断            | ① 按功能差异化 max_tokens（generate 512 / summarize 2048 / echo 2048 / profile 2048 / keywords 256）② 新增 `is_json_truncated()` 截断检测 ③ 新增 `_try_repair_truncated_json()` 部分提取 ④ 新增 `_extract_plain_text()` 降级文本提取 | `client.py`, `harness.py`, `ai.py`, `echo.py`, `profile.py` |
| 2   | 画像时序倒置         | ① 记录排序从 desc 改为 asc（最早在前）② v1_profile_update prompt 新增时序指引文字 ③ 每条记录含精确到分钟的时间戳                                                                                                                     | `profile.py`, `v1_profile_update.py`                        |
| 3   | Harness 未接入       | generate_questions 中接入 `evaluate_generate_question()` 评分，低分时自动降级为兜底问题                                                                                                                                              | `ai.py`                                                     |
| 4   | all_qa_text 丢弃     | ① 新增 `allQaContext` 变量传给 prompt ② v3_analyze 模板新增 `<all_qa_context>` 区块                                                                                                                                                  | `ai.py`, `v3_analyze.py`                                    |
| 5   | 追问关联不精确       | 追问优先选「有答案但还没有 follow_up」的问题，而非始终选最后一个                                                                                                                                                                     | `ai.py`                                                     |
| 6   | userProfile 未格式化 | 新增 `_format_user_profile_for_prompt()` 将 JSON 转为可读文本（特质描述 + 核心主题）                                                                                                                                                 | `ai.py`, `echo.py`, `profile.py`                            |
| 7   | 回响时间精度不足     | `_format_related_records` 含精确到分钟的时间戳，且按时间正序排列                                                                                                                                                                     | `echo.py`                                                   |
| 8   | 日期字段不一致       | 全部统一使用 `record_date` 作为主排序字段，`created_at` 补充时分                                                                                                                                                                     | `ai.py`, `echo.py`, `profile.py`                            |
| 11  | 降级截断不一致       | 所有功能的降级路径统一使用 `_extract_plain_text()` 提取纯文本 + 截断检测 + 部分提取三级策略                                                                                                                                          | `ai.py`, `echo.py`, `profile.py`                            |
| 12  | max_tokens 未差异化  | 定义 6 个功能专属常量，按输出量级差异化配置                                                                                                                                                                                          | `client.py`                                                 |

### 未修复的缺陷（4/12）

| #   | 缺陷                 | 未修复原因                                                                                   |
| --- | -------------------- | -------------------------------------------------------------------------------------------- |
| 9   | 自动触发生成未实现   | 需要前端配合修改 `/write` 页的保存流程，涉及页面跳转逻辑变更                                 |
| 10  | 回响缺少 AI 语义筛选 | 需要在关键词匹配和 AI 洞察之间增加一步 AI 筛选调用，会增加回响的 AI 调用次数从 2 次变为 3 次 |

**注**：v3_analyze (summarize 模式) 和 v1_echo 的 prompt 中也同步增加了时序指引文字。
