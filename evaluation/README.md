# MindTrace 单任务评测入口

本目录提供业务执行、trace、语义评分、作者复核和报告工具。业务运行经过真实 FastAPI 路由，使用独立 SQLite、逐案例新账户和可配置历史、画像与偏好。默认模型替身在本地返回合成数据。

## 作者反馈自动报告

```powershell
python -B evaluation/feedback_report.py --database backend/mindtrace.db --output "$env:TEMP/mindtrace-feedback-001"
python -B evaluation/feedback_report.py --snapshot "$env:TEMP/mindtrace-feedback-001/snapshot.json" --output "$env:TEMP/mindtrace-feedback-rebuilt-001"
```

第一条命令以只读事务读取本地数据库，自动生成 HTML、Markdown、JSON 指标、脱正文快照和来源口径。恰好一个账户有反馈时自动选择该账户。存在多个账户有反馈或尚无反馈时，使用 `--user-id` 明确选择账户。快照记录采集时间，重建报告保留原采集时间。

指标与应用内 `/api/think-guidance/feedback/metrics` 共用计算逻辑。

- 愿意回答率采用每个已保存问题身份的最新明确评价，分母为已评价问题数。同时报告评价覆盖率。
- 重生成操作通过操作ID去重，失败率的分母为已结束操作。处理中操作单列。
- 新版偏好率采用每对问题的最新比较，分母包括平局和两个都不好。比较修订次数另外记录。
- 首次生成按 trace ID 去重，重生成用量包含失败调用。用量缺失时完整总量为空，已知部分单列。元数据冲突的 trace 从已知总量中排除。
- 耗时报告有效样本数、中位数和 nearest-rank P95。展示至反馈间隔包含阅读和空闲时间。金额需结合固定费率或账单核算。

反馈报告基于单账户主动反馈的样本。历史记录缺失的首次生成用量保留为空，已删除记录不在快照中。当前数据可用于观察反馈与重生成体验，适配效果需要新的前向观察支持。

## 固定20篇开发集回归

```powershell
python -B evaluation/regression.py prepare --archive "已有测评资料包目录" --baseline-version 3.2 --output "$env:TEMP/mindtrace-regression20"
python -B evaluation/regression.py check --bundle "$env:TEMP/mindtrace-regression20" --output "$env:TEMP/mindtrace-regression-check-001"
```

prepare 核对已有20篇的来源、哈希、隔离上下文、历史请求及响应，冻结输入、基线输出、三版历史指标和原作者标注。默认基线为项目当前启用的3.2，可显式选择历史3.3或3.4。冻结包含私人开发材料，保存到本地工作区。

check 使用历史服务商响应经过当前真实路由，在隔离数据库中验证解析、校验、兜底、存储、trace和响应序列。报告位于输出目录的 `comparison/report.html`，原始运行位于 `run/`。缺例、技术断言失败、历史输出文本或风格变化使检查返回非零。提示词哈希变化单列，供后续真实验证使用。

回放模式新增真实请求为0。运行记录中的 provider usage 来自历史响应，回放耗时来自本地执行。该检查的结论范围为工程兼容性，质量改进指标保持未测量。

后续有明确候选改动及真实调用授权时，沿用同一冻结输入执行并比较。

```powershell
python -B evaluation/run.py --suite "$env:TEMP/mindtrace-regression20/suite.json" --mode live --max-provider-calls 60 --output "$env:TEMP/mindtrace-candidate-001"
python -B evaluation/regression.py compare --bundle "$env:TEMP/mindtrace-regression20" --run "$env:TEMP/mindtrace-candidate-001" --output "$env:TEMP/mindtrace-comparison-001"
python -B evaluation/regression.py compare --bundle "$env:TEMP/mindtrace-regression20" --run "$env:TEMP/mindtrace-candidate-001" --submission "作者导出的JSON路径" --output "$env:TEMP/mindtrace-comparison-reviewed-001"
```

compare 核对相同输入，记录逐例变化与技术退化，为发生变化的主问题生成隐藏版本的复核页面。导入评价后计算新版、旧版、平局、两个都不好与覆盖率。延伸问题变化保存在逐例输出差异中，历史整组评价保持自己的统计单位。资料包中的20篇已用于开发，受限测试目录另行管理。

```powershell
python -B -m unittest discover -s evaluation -p 'test_*.py'
```

工具测试覆盖评分规则、统计去重、用量缺失、账户隔离、快照重建、冻结哈希、比较标签映射和Auto Rubrics数据边界、筛选及请求预算。

## 运行与报告

在仓库根目录使用已安装 backend 依赖的 Python 执行。每次选择新输出目录，结果目录以创建时不存在为要求，避免覆盖历史运行。

```powershell
python -B evaluation/run.py --suite evaluation/smoke.json --output "$env:TEMP/mindtrace-smoke-001" --capture private
python -B evaluation/report.py "$env:TEMP/mindtrace-smoke-001"
python -B evaluation/test_evaluation.py
```

第一条命令执行14个合成场景并生成 report.html、metrics.json、run.json、suite.json、cases、traces及隔离数据库。退出码0代表全部场景断言通过。故障场景包含预期409和预期兜底，HTTP状态与场景通过分别统计。

场景支持 generate、follow_up、summarize、echo、profile，包含长文冷热缓存、画像与偏好、历史记录。suite.json需要 schema_version、role、allowed_uses和cases。role为synthetic、development或test，allowed_uses须包含evaluation。模板版本可用 --template-version 选择注册版本。

真实调用使用 --mode live，读取进程环境 AI_API_KEY，通过应用统一客户端请求。--max-provider-calls限制实际服务商请求数，默认100，包含应用重试。达到预算会记录budget_exhausted并返回非零退出码。合成故障注入仅适用于dry。

## 应用采集

启动后端前设置本地目录即可启用采集。

```powershell
$env:MINDTRACE_TRACE_DIR = "$env:TEMP/mindtrace-traces"
$env:MINDTRACE_TRACE_CONTENT = "metadata"
```

metadata保存内容哈希和结构化事件。private额外保存选定的输入输出正文。评测执行器的suite、cases及隔离数据库也含评测输入输出，--capture仅控制trace正文采集。完整运行目录应按本地私人数据管理。

每个trace拥有独立ID，每个span有父ID、开始结束时间及状态。评测标签包含run_id、case_id和trial_id。后台画像刷新通过trigger_trace_id关联触发请求。接口响应包含X-Trace-Id。

可核对上下文来源和记录版本、原文或概述选择、模板版本、模型参数、实际请求、关闭思考重试、外层重试、校验、兜底及存储结果。provider usage原样保存，缺失用量单列，只有全部调用用量已知时才给出总token。预算拦截通过dispatch_blocked记录，并从实际请求用量中排除。

耗时包含provider span、后端响应发送完成、后端调用完成以及TestClient往返。trace写入的本地开销包含在对应测量中。浏览器渲染完成时间和按费率计算的金额仍待接入。服务商的reasoning_content正文不属于采集字段。

## 既有材料与作者复核

```powershell
python -B evaluation/review.py prepare --archive "已有测评资料包目录" --output "$env:TEMP/mindtrace-review-001"
python -B evaluation/review.py import --bundle "$env:TEMP/mindtrace-review-001/review_bundle.json" --submission "作者导出的JSON路径" --output "$env:TEMP/author-review-001.json"
```

prepare读取已有20篇开发记录、150条问题、57条作者事件和历史评分，生成20对主问题的review.html、稳定问题映射、judge_jobs.json及历史诊断数据。页面隐藏版本并固定打乱左右顺序，支持逐条回答意愿、相对偏好、跳过、导出和恢复。完整本地文件保留版本映射。导入校验批次、问题身份、顺序、重复与标签，缺失保持为空。

原版主问题标签和整组新旧偏好按各自评价单位保留。现有历史反馈已足够支持初步评分器校准，复核页面可在出现明确分歧时按需使用。

## 语义评分与人评比较

```powershell
python -B evaluation/judge.py --jobs "$env:TEMP/mindtrace-review-001/judge_jobs.json" --rubric evaluation/judge_rubric.md --output "$env:TEMP/mindtrace-judge-001" --max-provider-calls 60
python -B evaluation/calibrate.py --diagnostics "$env:TEMP/mindtrace-review-001/historical_diagnostics.json" --output "$env:TEMP/historical-calibration.json"
```

judge默认dry，以占位分数验证数据通路。真实评分添加 --mode live，须使用有相应用途授权的正文。每题评F事实前提、R理解相关性、C表达可回答性、E思考推进，1—3分，并核对证据引用。输入仅含正文、原问题及固定评分标准，作者标签在评分完成后由calibrate读取。输出保存评分、trace、提示词快照、模型参数、哈希、进度及执行报告。

更换评分标准时，可用 --grader-version 给该配置明确的版本名。每次运行同时保存实际rubric和完整提示词的SHA-256，汇总前应核对配置版本及哈希。

若思考占用输出预算而导致评分JSON截断，可以在新的重试运行中使用 --disable-thinking。重试运行保持自己的参数及trace，汇总时按题选择第一次校验通过的评分，并计入全部失败调用费用。评估首次完成率时保留原始失败。首次真实运行暴露了这一故障，新增开关用于在2048 token上限内完成结构化评分。

真实评分完成后运行以下命令。

```powershell
python -B evaluation/calibrate.py --diagnostics "$env:TEMP/mindtrace-review-001/historical_diagnostics.json" --grades "真实评分目录/grades.jsonl" --output "$env:TEMP/fresh-calibration.json"
```

calibrate拒绝dry分数，校验问题身份及输入哈希，报告覆盖、二元混淆矩阵、一致率、失败检出率、接受样本识别率与逐例分歧。勉强接受单列。当前四项均至少2分到接受预测的映射为预先固定的诊断假设，需由新评分检验。

既有历史分数形成时已知作者反馈。历史比较作为回顾诊断保存。20篇属于反复用于开发的材料，进一步验证评分器泛化需要新的独立标注材料。作者是否获得新的观察仍需实际体验反馈。

## 数据用途与版本

执行与评分读取显式清单，保存role与allowed_uses。Auto Rubrics入口只接受允许rubric_learning的development数据，受限测试材料不进入规则学习。当前没有模型参数训练，也不自动发布或替换线上rubric。

历史运行及manifest保持冻结。当前源码变化后，用当前代码对历史源码哈希做一致性校验会报告差异。新运行保存自己的代码、场景、依赖、模板及评分器版本，跨版本比较需使用对应快照。

测试命令覆盖完整后端和本目录规则测试。9项Bash相关测试在当前Windows环境跳过。整组补标页已在Chromium的1280与390宽度检查展示、导出和恢复；完整键盘与读屏体验仍可继续验收。

## Auto Rubrics 开发流水线

当前目标单位先用历史整组输出偏好，线上单问题偏好另建批次，不混用。执行器只生成candidate，完整规则集端到端对照、独立验证和版本发布仍是后续步骤。所有dry分数和选择结果仅验证工程行为。

历史数据准备及补标导入：

```powershell
python -B evaluation/autorubric_data.py prepare --bundle "冻结20篇资料包" --output "新的数据准备目录"
python -B evaluation/autorubric_data.py import --dataset "数据准备目录/dataset.json" --bundle "数据准备目录/review_bundle.json" --submission "作者评价.json" --output "新的标注版本目录"
```

每次导入核对批次、左右输出身份、数据哈希和评价版本。差不多、各有优点、两个都不好保留；相对胜出不推断为绝对接受。空白行不制造标注。现有20篇已反复参与开发，分组筛选成绩只作开发诊断。

先运行完整离线演练：

```powershell
python -B evaluation/autorubric.py dry-pipeline --dataset "数据目录/dataset.json" --output "新的离线演练目录"
```

演练产生split.json、挖掘与清洗任务、pool.json、逐规则双顺序matrix.json、200轮Bootstrap和交叉验证贪心筛选报告。占位评委一律弃权，预期不会选出有效规则。全程不发送真实请求。

真实任务按阶段冻结，先查看plan的任务数量、单次最大输出token及建议请求上限，再运行已授权任务：

```powershell
python -B evaluation/autorubric.py split --dataset "数据目录/dataset.json" --output "split.json"
python -B evaluation/autorubric.py discovery-plan --dataset "数据目录/dataset.json" --split "split.json" --output "discovery-plan.json"
python -B evaluation/autorubric_jobs.py --plan "discovery-plan.json" --output "discovery-run" --mode live --max-provider-calls 具体已授权上限
python -B evaluation/autorubric.py cleaning-plan --dataset "数据目录/dataset.json" --split "split.json" --run "discovery-run" --output "cleaning-plan.json"
# 用autorubric_jobs.py执行cleaning-plan后，生成跨批语义合并任务。
python -B evaluation/autorubric.py merge-plan --dataset "数据目录/dataset.json" --split "split.json" --run "cleaning-run" --output "merge-plan.json"
# 用autorubric_jobs.py执行merge-plan后，生成规则池。
python -B evaluation/autorubric.py pool --dataset "数据目录/dataset.json" --split "split.json" --run "merge-run" --output "pool.json"
python -B evaluation/autorubric.py matrix-plan --dataset "数据目录/dataset.json" --split "split.json" --pool "pool.json" --output "matrix-plan.json"
# 用autorubric_jobs.py执行matrix-plan后，收集归一化判断矩阵。
python -B evaluation/autorubric.py collect --run "matrix-run" --output "matrix.json"
python -B evaluation/autorubric_select.py --dataset "数据目录/dataset.json" --split "split.json" --pool "pool.json" --matrix "matrix.json" --output "selection-report"
```

AI请求全部通过应用统一客户端；挖掘/清洗单次最多4096输出token，逐规则评分2048，统一关闭思考。运行目录绑定计划、模式和请求总上限；原目录恢复运行复用通过校验的结果，不重置预算。实际请求（包括重试）在发送前记账。进程锁防止并发重复消费预算；崩溃遗留锁需确认进程已退出后再人工移除。含正文的私有trace与结果必须放在本地私有输出目录。

候选规则由挖掘分组产生，筛选分组只做评分与选择。模型清洗负责拆分、泛化、语义合并和冲突记录；程序验证结构和来源并合并完全重复项。语义清洗仍需复核，程序不会把“格式合格”当作“规则可信”。逐规则评分不含作者标签、解释或来源案例；A/B交换后映射回固定输出。交换判断冲突或重复不稳定时记弃权，漏掉的请求会导致矩阵不完整错误。

Bootstrap默认200次，按有明确胜负的筛选组有放回抽取ceil(0.7×组数)次；每轮重复组保留身份和权重，不跨折。每轮执行同一贪心选择，默认入选频率至少0.6形成稳定池。再在完整筛选集上进行贪心选择。默认最多5折、8条规则，实际折数不超过有效组数；少于2组不选规则。规则等权投票，平票弃权，弃权计入总体未答对，另报覆盖率和已回答准确率。

此处交叉验证是开发阶段逐折比较候选组合，等权投票没有待拟合参数。折分数被用于选择规则，因此不是独立泛化估计；没有声称执行了外层嵌套交叉验证。阈值、种子、抽样组、逐步候选增益与停止原因全部保存。频率阈值等是首版可配置开发默认值，不是经独立数据验证的验收标准。

清洗每批最多处理3条原始规则，并提供其来源正文、两版输出与作者偏好解释。每条来源均有处理记录。跨批语义合并仅返回代表规则ID、成员ID及理由，程序验证完整分区并合并来源。候选条数由材料支持程度决定。语义准入复核记录保留或隔离原因。

同口径基线计划使用以下入口。

```powershell
python -B evaluation/autorubric_baselines.py --dataset "数据目录/dataset.json" --split "split.json" --rubric evaluation/judge_rubric.md --output "comparison-plan.json"
python -B evaluation/autorubric_jobs.py --plan "comparison-plan.json" --output "comparison-dry" --mode dry --max-provider-calls 计划任务数
# 真实执行使用mode live和已授权的请求上限。
python -B evaluation/autorubric.py collect --run "comparison-run" --output "comparison-matrix.json"
```

计划包含直接比较和固定F/R/C/E两个条件，均交换左右顺序。已有单主问题标准适配为整组输出比较，计划保存这项适配及标准文件哈希。评委输入仅包含正文、左右输出与规则，作者标签用于本地统计。结果按相同案例、相同单位与自动规则比较。最终规则只有一条时，可复用该条规则已完成的同配置判断。

## 从线上反馈导出学习批次

首次生成及成功重生成已保存sanitized应用输入快照：正文、渲染消息、模型参数、模板版本、输出身份和哈希。每个问题引用原generation_id；克隆后未改的问题仍指向原生成记录。重生成快照指向反馈事件，实际重试参数和用量仍查trace或反馈metrics。快照不出现在普通引导接口，账户JSON导出包含它，删除业务记录时随引导一起删除。旧记录缺失快照保持未知。

```powershell
python -B evaluation/autorubric_export.py --database "backend/mindtrace.db" --manifest "development-records.json" --output "新的线上偏好批次"
```

manifest需包含role="development"、allowed_uses=["rubric_learning"]、user_id和明确的record_ids列表；可用event_groups声明相关事件分组。导出只读指定账户仍有效的记录，保存单问题评价、来源事件及quarantine.json。缺少快照、输出不匹配、日记版本改变均隔离；文字反馈可能新增事实，需核对后把event_id加入reviewed_feedback_context_ids再导出。这样的样本仍标记为反馈条件下的重生成，不能冒充同输入直接换prompt的对照。已有副本不随线上删除自动清除，后续批次需重新按当前用途和记录状态导出。
