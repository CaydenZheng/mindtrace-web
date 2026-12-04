# MindTrace 单任务评测入口

## 技术报告

- [评测器报告](technical-report/README.md)记录评分规则、人工一致率与校验重试。
- [生成优化报告](generation-report/README.md)记录同一评分标准下的问句质量对照、生成指令和逐轮结果。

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

Bootstrap默认200次，按有明确胜负的训练组有放回抽取ceil(0.7×组数)次；重复组的抽样次数作为组权重。贪心目标为加权的组平均准确率，避免对每组分别归一化后丢失重复抽样权重。按入选频率排序取Top-K（默认8），再在训练数据上贪心选择。旧版0.6频率阈值仅通过显式参数保留作历史对照。规则等权投票，平票弃权，弃权计入总体未答对，另报覆盖率和已回答准确率。

修订后的交叉验证最多5折，按事件组留出；每折只用训练组完成全部Bootstrap、频率筛选与贪心选择，再评留出组。折外成绩单独报告，最终候选仍用完整开发筛选数据拟合。历史20篇反复用于开发，规则池也已冻结，本结果是固定规则池条件下的开发诊断，不能作为独立测试结论。阈值、种子、抽样组、逐步候选增益与停止原因全部保存。

2026-11-18修订：CLI的新挖掘计划默认v2，3轮×优点/缺点两个方向；评分默认3次重复×AB/BA两个顺序。Python旧接口仍默认legacy，历史计划保持冻结；CLI可显式设置`--protocol legacy --rounds 1 --repetitions 1`。生成计划本身不调用模型，任务数量增加后必须重新核对预算。

v2评分先记录两侧适用性、0–3违反程度、正文和输出逐字证据，再计算规则结论。程序拒绝引用不存在、评分与适用性冲突、胜负与评分矛盾等结果。它只能检查出处与逻辑一致性，不能证明语义理解正确。顺序冲突、重复冲突、打平、不适用分开统计；当前严格弃权汇总保留供对照，并非新增的质量标准。

来源校验及修订入口：

```powershell
python -B evaluation/autorubric.py source-check-plan --dataset "dataset.json" --split "split.json" --pool "pool.json" --output "source-plan.json"
# 执行已授权计划并collect得到source-matrix.json后：
python -B evaluation/autorubric.py source-report --dataset "dataset.json" --split "split.json" --pool "pool.json" --matrix "source-matrix.json" --output "source-report.json"
python -B evaluation/autorubric.py revision-plan --dataset "dataset.json" --split "split.json" --pool "pool.json" --matrix "source-matrix.json" --revision-round 1 --output "revision-plan.json"
# 修订结果仍须清洗、合并、语义复核和重新校验，不能直接启用。
python -B evaluation/autorubric.py fullset-plan --dataset "dataset.json" --split "split.json" --pool "pool.json" --selection "selection/selection.json" --output "fullset-plan.json"
```

来源报告只用规则的发现组来源样本，按适用次数报告偏好侧/次选侧违反率，并记录方向、顺序冲突和重复稳定性。两侧共有缺陷单列，可支持约束，不强制该规则复现整组偏好。修订任务仅使用原发现组的标签与证据，记录父规则和校验报告；显式轮次限1–2，每轮后需新校验。状态始终candidate。来源矩阵、整组规则矩阵与诊断矩阵不能进入逐规则选择器。完整规则集任务必须提供同版本、非空选择结果。

清洗每批最多处理3条原始规则，并提供其来源正文、两版输出与作者偏好解释。每条来源均有处理记录。跨批语义合并仅返回代表规则ID、成员ID及理由，程序验证完整分区并合并来源。候选条数由材料支持程度决定。语义准入复核记录保留或隔离原因。

同口径基线计划使用以下入口。

```powershell
python -B evaluation/autorubric_baselines.py --dataset "数据目录/dataset.json" --split "split.json" --rubric evaluation/judge_rubric.md --output "comparison-plan.json"
python -B evaluation/autorubric_jobs.py --plan "comparison-plan.json" --output "comparison-dry" --mode dry --max-provider-calls 计划任务数
# 真实执行使用mode live和已授权的请求上限。
python -B evaluation/autorubric.py collect --run "comparison-run" --output "comparison-matrix.json"
```

计划包含直接比较和固定F/R/C/E两个条件，均交换左右顺序。已有单主问题标准适配为整组输出比较，计划保存这项适配及标准文件哈希。评委输入仅包含正文、左右输出与规则，作者标签用于本地统计。结果按相同案例、相同单位与自动规则比较。最终规则只有一条时，可复用该条规则已完成的同配置判断。

## 二元候选协议与自动来源修订（2026-11-18）

此协议作为待验证候选加入，旧legacy/v2冻结计划继续可读取，CLI默认尚未切换。使用`--protocol binary`显式生成二元计划。

二元规则在text/when/check/abstain之外必须带pass_when、fail_when、insufficient_when，所有条件参与规则ID计算，清洗和合并不能丢弃。判断只返回assessments，每侧记录适用性、pass/fail/insufficient_evidence及简短逐字证据；明确不适用时verdict为null。模型不得返回数值分数或winner。

程序推导单条方向：双方适用且pass/fail不同才有胜负；双方同为pass或fail为tie；双方不适用为not_applicable；其余为abstain。完整规则集暂用等权方向票，并保存算法版本；这项工程选择仍需与直接成对判断做质量对照。原响应保存在evidence，计算结果另存derived。代码校验出处与状态，不证明语义正确。

二元来源报告的违反率分母只包含适用且明确pass/fail的判断，证据不足单列，不得充当“未违反”。共有缺陷保留作约束证据，来源验证通过仍是candidate。

自动循环入口（默认离线，不需API密钥）：

```powershell
python -B evaluation/autorubric_cycle.py --dataset "dataset.json" --split "split.json" --case-ids I01 I08 --output "新的循环目录" --mode dry --max-provider-calls 200 --max-revisions 2
```

循环依次执行二元挖掘→语义清洗→去重→来源验证→按失败反馈修订→重新清洗与验证。最多修订2轮，无候选或规则未改变即停。保存每版规则、来源评分、父规则、修订原因和语义清洗记录。仅允许发现组明确偏好样本进入学习；筛选组标签不进入修订。离线循环可用占位结果演练修订路径，所有产物保持dry，不可作真实质量证据。

`--max-provider-calls`是整个循环所有阶段和重试共用的上限；dry时记录模拟次数并另报真实请求为0，live时逐次发送前记账。恢复必须保持模式、数据、代码、案例和预算不变。live需要事先批准覆盖整个动态循环的数据用途与总预算，并设置API配置；本轮未执行live循环。阶段执行器仍只负责自己的冻结计划，不能单独重跑不同阶段来代替循环总预算。

`binary_comparison_plan`生成相同正文、两版输出、完整规则条件和任务上下文的两条件对照：二元逐侧判断与直接成对比较。左右互换并重复，任务顺序用固定种子打散。初次有效率、重试后稳定性、偏好一致率及token成本须分别报告；不能将技术失败当作业务弃权，也不能把三篇诊断样本当独立测试集。手工规则草案明确标记author_feedback_draft，不能宣传为模型自动发现的结果。

## 评分协议方向修复与事实前提诊断（2026-11-18）

`binary_comparison_plan`现在默认`protocol='v2'`：原二元协议对照新增`judge_pairwise_v2`。
成对协议使用`preferred_output`，明确表示更符合规则、违反更轻的一侧，并单列左右适用性。
程序拒绝“双不适用却返回平局或胜负”、混合适用性硬判、缺失或伪造引用。
理由与方向的语义一致性仍须复核，格式校验不能自动证明它正确。
`protocol='v1'`只用于重建历史计划；旧冻结计划、原始结果和旧字段不改写。

`include_premise=True`增加第三条件`judge_binary_premise`，仅用于事实前提类规则的诊断。
在原二元侧证据上新增`premise_checks`：短前提、既定事实/开放探索、支持状态及逐字引用。
相关既定事实不获支持时要求fail，证据不确定时不能pass；开放探索的未知答案不算虚构。
两侧共同失败仍是tie，原始fail证据保留。新协议尚未经过真实质量验证，不替换自动学习循环的默认协议。

三条件计划使用相同输入、规则、上下文与参数，交换左右并重复，随机打散调用顺序。
使用`diagnostic_report`报告各条件稳定性；共有缺陷命中、不适用识别、理由方向矛盾另作语义复核。
只凭3个开发案例不能宣布泛化或生成质量提升。真实调用必须按新冻结清单确认预算。
恢复执行额外检查诊断协议文件哈希，不能跨实现继续旧运行。

## 非决策说明兼容与首答保留（2026-11-18）

`judge_binary_premise_notes_v2`是显式选择的解析兼容版本，提示词保持原前提协议不变。
它仅允许`premise_checks`条目多带文本`reason`，将其留在原始结果并在`derived.compatibility_notes`记录；
判决、引用和其他核心字段不改写。缺失证据、虚假引用、证据与结论冲突、额外winner等仍拒绝。
旧`judge_binary_premise`保持严格校验，历史报告不按新解析器重新记分。新版不代表复杂前提协议已值得启用。

新计划可冻结`invalid_result_policy="retain"`：首次交给评测校验的响应失败后，记录`raw_response`和错误，
继续其他任务；再次恢复该计划也不重抽此项。所有任务均有结果但包含无效项时返回`completed_with_invalid`，
另报`invalid_tasks`。`collect_results`仍拒绝不完整的有效矩阵，无效响应不能伪装成平局或弃权。
该选项约束评测校验失败后的重采样，不改变应用客户端的传输错误重试；实际请求仍共享预算。
未设置此字段的旧计划保留原重试行为。新诊断优先使用retain并单独报告首次有效率。

合成最小对照只诊断“是否擅自添加事实”，不是原有偏好对训练数据或产品完整质量标准。
演示与诊断按主题分开；助手拟定标签注明来源，用户未确认的边界例不进入few-shot或成绩统计。
已知文本缺损先隔离，不能用“证据不足”掩盖数据损坏。尚未验证的规则边界不能据此自动改写正式规则池。

## 合成单规则执行诊断（2026-11-18）

`autorubric_atomic.atomic_plan`用于少量合成样例的规则执行诊断，比较同一规则“不给示例／给示例”。
每次只评一个问题，输出pass/fail/insufficient_evidence及短证据，不输出胜负或复杂前提列表。
演示和诊断主题隔离，目标标签不发送；演示标签会发送。已知缺损数据隔离，待作者确认的边界不能冻结入计划。
该数据不是AutoRubric偏好对学习集，不进入Bootstrap或交叉验证选择器；正式学习流程保持原样。

计划显式标记`atomic_diagnostic`、`synthetic_only`、`independent_test=False`，并使用retain保留首次无效响应。
`atomic_report`把无效、缺失、证据不足都计入总分母，分别输出混淆计数，不将其视作通过。
样例标签由构造者设定，报告称“与构造目标一致率”，不冒充独立人评准确率。
少量单次诊断不能估计重复稳定性或证明产品效果；模型用量与耗时仍通过统一客户端trace取得。

## 事实支持边界1.1候选（2026-11-18）

`FACT_RULE`仍保留原1.0；`FACT_RULE_V11`允许正文通常语义、次数及明确指代支持的经历，
同时要求不能从已有经历继续补出上次的具体内容。提及某事件与参与该事件仍须区分。
这是手工修订的诊断候选，未进入正式AutoRubric规则池，也没有改业务生成模板。

`boundary_plan`对同一问题以新旧规则各重复判断，保持模型、输出结构及无示例条件一致。
真实问题保存原pair/question/output身份，仅问题正文进入评分；作者解释、标签和身份留在本地。
使用单问题单位，不能把原整组偏好当作单条事实金标。真实材料和合成回归的计数分开，
报告同时列任务分母和不同问题数；重复判断不能算成独立新样本。首次无效响应仍保留不重抽。

## 从线上反馈导出学习批次（用法）

首次生成及成功重生成已保存sanitized应用输入快照：正文、渲染消息、模型参数、模板版本、输出身份和哈希。每个问题引用原generation_id；克隆后未改的问题仍指向原生成记录。重生成快照指向反馈事件，实际重试参数和用量仍查trace或反馈metrics。快照不出现在普通引导接口，账户JSON导出包含它，删除业务记录时随引导一起删除。旧记录缺失快照保持未知。

```powershell
python -B evaluation/autorubric_export.py --database "backend/mindtrace.db" --manifest "development-records.json" --output "新的线上偏好批次"
```

manifest需包含role="development"、allowed_uses=["rubric_learning"]、user_id和明确的record_ids列表；可用event_groups声明相关事件分组。导出只读指定账户仍有效的记录，保存单问题评价、来源事件及quarantine.json。缺少快照、输出不匹配、日记版本改变均隔离；文字反馈可能新增事实，需核对后把event_id加入reviewed_feedback_context_ids再导出。这样的样本仍标记为反馈条件下的重生成，不能冒充同输入直接换prompt的对照。已有副本不随线上删除自动清除，后续批次需重新按当前用途和记录状态导出。
