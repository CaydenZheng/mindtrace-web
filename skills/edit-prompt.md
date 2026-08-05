# Skill: edit-prompt — 修改 AI 提示词的标准工序

> 适用：改提问风格/规则/输出格式（generate_question、analyze_answer、echo、profile_update 等模板）。
> 高频任务，vibe coder 最常用。**逐步执行，每步验证，未过校验不许提交。**

## 工序（7 步）

### ① 读现状（动手前必做，不猜接口）

- 读 `backend/ai/prompts/registry.py`：目标模板的注册方式（`register()` 同版本号去重，`get_latest()` 返回**最后注册**的版本）
- 读目标模板全文（`backend/ai/prompts/v3_*.py` 或 `v1_*.py`）：记录当前 `version`、`variables` 列表、输出 JSON 结构
- 找调用处：`grep -rn 'fill_template("模板名"' backend/routers/` —— 确认传了哪些变量

### ② 保留旧版（版本号机制）

当前体系：主力文件 `v3_generate.py`（version="3.2"），旧版归档为 `v3_0_generate.py`（3.0）、`v3_1_generate.py`（3.1），registry 按旧→新顺序注册。升级流程：

```bash
# 以 generate_question 升 3.3 为例：
# 1) 旧版归档：当前主力复制为 v3_2_generate.py（常量改名 v3_2_generate_question，version 保持 "3.2"）
cp backend/ai/prompts/v3_generate.py backend/ai/prompts/v3_2_generate.py
# 2) 主力文件 v3_generate.py 内容更新，version 改为 "3.3"
# 3) registry.py：import v3_2_generate 并 register()，位置必须在 v3_generate 的 register 之前（保证 get_latest 返回新版）
```

### ③ 改模板

- 只改 `backend/ai/prompts/` 下的文件（模板与业务代码分离）
- 条件区块用 `{% if var %}`（Jinja2），**禁止字符串拼接**
- ⚠️ **输出 JSON 结构变更 → 必须同步 `backend/ai/harness.py` 的解析/评估**（历史教训：v3 格式不匹配曾导致 100% 走兜底问题）

### ④ 同步 variables

- 模板末尾 `variables=[...]` 列表 = 调用处 `fill_template(name, {...})` 传参，**两边必须一致**
- 新增/删除/改名变量 → 同步修改调用处

### ⑤ 版本号 +1

- `version="3.1"` → `"3.2"`（评估记录与故障排查依赖版本号）

### ⑥ 自测（golden tests）

```bash
cd backend && python -m pytest -q    # 全绿才继续
```

- 输出格式变更 → 同步更新 `tests/test_harness.py` 中对应样例
- 新样例随模板版本积累（典型输入 → 人工验收过的输出），即项目 AI 质量史

### ⑦ 提交

- `git add` 仅涉及文件（模板 + registry + 测试 + 文档），禁止 `git add .`
- commit message：`feat: 简述（模板名 vX.Y→vX.Z）`

## 验证清单（全部满足才算完成）

- [ ] `python -m pytest -q` 全绿（含受影响样例）
- [ ] `fill_template()` 渲染无缺失变量警告；`get_version(旧版号)` 仍可取
- [ ] 版本号已 +1
- [ ] 输出格式未变，或 harness 解析/评估已同步
- [ ] AI 冒烟：启动后端真实走一遍，打印 AI 输出**全文**核对（问题引用记录细节、字数在限、数量合规）
- [ ] AI 行为变更记录到维护者指定的变更日志（如有）
