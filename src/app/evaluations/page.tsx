"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AuthGuard } from "@/app/components/AuthGuard";
import { api } from "@/lib/api-client";

const base = "/api/evaluations";
const panel = "rounded-xl border border-[var(--border)] bg-[var(--card)] p-5";
const input =
  "w-full rounded-md border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-sm";
const button =
  "rounded-md border border-[var(--border)] px-3 py-2 text-sm hover:bg-muted disabled:opacity-50";
const primary =
  "rounded-md bg-[var(--foreground)] px-4 py-2 text-sm text-[var(--background)] disabled:opacity-50";

const experiments = {
  judge: "评委校准",
  ablation: "单变量消融",
  autorubric: "AutoRubric 归纳验证",
  generation_ab: "生成版本 A/B",
  validation_regression: "校验失败回归",
};
const statuses: Record<string, string> = {
  queued: "排队中",
  running: "运行中",
  completed: "已完成",
  blocked: "计分未放行",
  failed: "执行失败",
  cancelled: "已取消",
  waiting: "待运行",
  valid: "已校验",
  invalid: "校验失败",
  pass: "通过",
  fail: "违反",
  insufficient_evidence: "证据不足",
  invalid_result: "无有效结果",
  dry: "离线演练",
  live: "真实调用",
  replay: "历史回放",
};
const comparisonLabels: Record<string, string> = {
  regression: "退化",
  improved: "改善",
  both_missed: "两版均错",
  invalid: "校验失败",
  changed: "判定变化",
  manual: "人工规则",
  simple: "OpenJudge Simple",
  iterative: "OpenJudge Iterative",
};
type Experiment = keyof typeof experiments;
type Asset = {
  id: string;
  title: string;
  kind: string;
  case_count?: number;
  status?: string;
};
type Options = {
  rules: Record<string, string>;
  generation_versions: string[];
  live_available: boolean;
};
type Run = {
  id: string;
  status: string;
  experiment: Experiment;
  mode: string;
  provider_calls: number;
  dataset?: { title: string };
  error?: string;
  cases: number;
  created_at: string;
};
type Task = {
  id: string;
  stage: string;
  status: string;
  payload: {
    group?: string;
    case?: {
      id: string;
      diary: string;
      question: string;
      expected: Record<string, string>;
    };
    arm?: string;
    trial?: number;
    rules?: string[];
    case_id?: string;
  };
  result: {
    labels?: Record<string, string>;
    observations?: unknown;
    error?: string;
  } | null;
};
type Score = {
  planned: number;
  labeled: number;
  matched: number;
  valid: number;
  insufficient: number;
  common_valid_matched: number;
  common_valid_labeled: number;
  repeat_agreed: number;
  repeat_comparable: number;
};
type RunDetail = Run & {
  tasks: Task[];
  result?: {
    scores?: Record<string, Score>;
    groups_valid?: number;
    groups_planned?: number;
    usage?: {
      attempts: number;
      retries: number;
      first_attempt_valid: number;
      first_attempt_count: number;
      known_total_tokens: number;
      unknown_usage_calls: number;
      elapsed_ms: number;
    };
    generated?: {
      question: string;
      case_id: string;
      arm: string;
      trial: number;
      accepted?: boolean;
    }[];
    historical_feedback?: unknown;
    candidates?: unknown[];
    comparisons?: unknown[];
    comparison_metrics?: Record<
      string,
      {
        planned: number;
        valid: number;
        matched: number;
        swap_agreed: number;
        swap_comparable: number;
      }
    >;
    pair_review?: {
      case_id: string;
      trial: number;
      rule: string;
      expected: string | null;
      verdicts: Record<string, string>;
      status: string;
    }[];
  };
};
type Blind = {
  case_id: string;
  diary: string;
  trial: number;
  choices: string[];
};

const fmt = (value: string | undefined) =>
  value ? (statuses[value] ?? value) : "—";
const ratio = (a?: number, b?: number) => (b ? a + " / " + b : "—");

function Json({ value }: { value: unknown }) {
  return (
    <pre className="overflow-x-auto whitespace-pre-wrap break-words rounded-lg bg-muted/40 p-3 text-xs">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

function Workbench() {
  const [assets, setAssets] = useState<Asset[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [options, setOptions] = useState<Options>();
  const [experiment, setExperiment] = useState<Experiment>("judge");
  const [dataset, setDataset] = useState("");
  const [judge, setJudge] = useState("builtin-stepwise");
  const [secondJudge, setSecondJudge] = useState("");
  const [focus, setFocus] = useState("ambiguous_reference");
  const [partition, setPartition] = useState("");
  const [repetitions, setRepetitions] = useState(1);
  const [generation, setGeneration] = useState<[string, string]>(["", ""]);
  const [mode, setMode] = useState<"dry" | "live">("dry");
  const [budget, setBudget] = useState(0);
  const [confirmed, setConfirmed] = useState(false);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [active, setActive] = useState("");
  const [detail, setDetail] = useState<RunDetail>();
  const [onlyIssues, setOnlyIssues] = useState(true);
  const [attempts, setAttempts] = useState<Record<string, unknown>>({});
  const [blind, setBlind] = useState<Blind>();
  const [choice, setChoice] = useState("left");
  const [reason, setReason] = useState("");
  const [rubricDraft, setRubricDraft] = useState("");
  const [rubricTitle, setRubricTitle] = useState("");
  const [changedRule, setChangedRule] = useState("");
  const [labelReview, setLabelReview] = useState<{
    caseId: string;
    labels: string;
    reason: string;
  }>();
  const [recomputed, setRecomputed] = useState<unknown>();

  const refresh = async () => {
    const [nextAssets, nextRuns, nextOptions] = await Promise.all([
      api.get<Asset[]>(base + "/assets"),
      api.get<Run[]>(base + "/runs"),
      api.get<Options>(base + "/options"),
    ]);
    setAssets(nextAssets);
    setRuns(nextRuns);
    setOptions(nextOptions);
  };

  useEffect(() => {
    const timer = setTimeout(() => {
      void refresh().catch((error: Error) => setStatus(error.message));
    }, 0);
    return () => clearTimeout(timer);
  }, []);
  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const result = await api.get<RunDetail>(base + "/runs/" + active);
        if (cancelled) return;
        setDetail(result);
        setRuns((current) => [
          result,
          ...current.filter((run) => run.id !== active),
        ]);
        if (result.status === "queued" || result.status === "running")
          timer = setTimeout(poll, 1500);
      } catch (error) {
        if (!cancelled) setStatus((error as Error).message);
      }
    };
    void poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [active]);

  const tabulate = (runId: string) => {
    if (active === runId && detail) return;
    setActive(runId);
    setDetail(undefined);
    setAttempts({});
    setBlind(undefined);
    setLabelReview(undefined);
    setRecomputed(undefined);
  };

  const execute = async (action: () => Promise<void>) => {
    setBusy(true);
    setStatus("");
    try {
      await action();
    } catch (error) {
      setStatus((error as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const start = () =>
    execute(async () => {
      const run = await api.post<Run>(base + "/runs", {
        operation_id: crypto.randomUUID(),
        experiment,
        dataset_id: dataset || null,
        judge_ids: experiment === "ablation" ? [judge, secondJudge] : [judge],
        focus_rule: experiment === "ablation" ? focus : null,
        partition: partition || null,
        repetitions,
        generation_versions:
          experiment === "generation_ab" && generation.every(Boolean)
            ? generation
            : null,
        mode,
        max_provider_calls: mode === "live" ? budget : 0,
        live_confirmed: confirmed,
      });
      setConfirmed(false);
      tabulate(run.id);
    });

  const issues = (task: Task) =>
    task.status !== "valid" ||
    task.result?.error ||
    task.payload.rules?.some((rule) => {
      const expected = task.payload.case?.expected[rule];
      const result = task.result?.labels?.[rule];
      return expected
        ? result !== expected
        : result === "fail" || result === "insufficient_evidence";
    });
  const tasks =
    detail?.tasks.filter((task) => !onlyIssues || issues(task)) ?? [];
  const assetJudges = assets.filter((item) => item.kind === "judge");

  return (
    <main className="mx-auto max-w-6xl space-y-5 px-4 py-8">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <Link
            href="/settings"
            className="text-sm text-muted-foreground hover:underline"
          >
            返回设置
          </Link>
          <h1 className="mt-2 text-3xl font-semibold">评测工作台</h1>
        </div>
        <button
          className={button}
          onClick={() => void execute(refresh)}
          disabled={busy}
        >
          刷新
        </button>
      </header>
      {status && (
        <p
          role="alert"
          className="rounded-lg border border-[var(--border)] p-3 text-sm"
        >
          {status}
        </p>
      )}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <section className={panel}>
          <h2 className="mb-4 font-semibold">创建运行</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="space-y-1 text-sm">
              实验
              <select
                className={input}
                value={experiment}
                onChange={(event) => {
                  setExperiment(event.target.value as Experiment);
                  setPartition("");
                }}
              >
                {Object.entries(experiments).map(([key, name]) => (
                  <option key={key} value={key}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            {experiment !== "validation_regression" && (
              <>
                <label className="space-y-1 text-sm">
                  数据集
                  <select
                    className={input}
                    value={dataset}
                    onChange={(event) => setDataset(event.target.value)}
                  >
                    <option value="">选择数据集</option>
                    {assets
                      .filter((item) => item.kind === "dataset")
                      .map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.title}（{item.case_count}）
                        </option>
                      ))}
                  </select>
                </label>
                <label className="space-y-1 text-sm">
                  评委版本{experiment === "ablation" && " A"}
                  <select
                    className={input}
                    value={judge}
                    onChange={(event) => setJudge(event.target.value)}
                  >
                    {assetJudges.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.title}
                      </option>
                    ))}
                  </select>
                </label>
                {experiment === "ablation" && (
                  <>
                    <label className="space-y-1 text-sm">
                      评委版本 B
                      <select
                        className={input}
                        value={secondJudge}
                        onChange={(event) => setSecondJudge(event.target.value)}
                      >
                        <option value="">选择版本</option>
                        {assetJudges
                          .filter((item) => item.id !== judge)
                          .map((item) => (
                            <option key={item.id} value={item.id}>
                              {item.title}
                            </option>
                          ))}
                      </select>
                    </label>
                    <label className="space-y-1 text-sm">
                      变更目标
                      <select
                        className={input}
                        value={focus}
                        onChange={(event) => setFocus(event.target.value)}
                      >
                        {Object.entries(options?.rules ?? {}).map(
                          ([key, name]) => (
                            <option key={key} value={key}>
                              {name}
                            </option>
                          ),
                        )}
                        <option value="depth">深度共用判断</option>
                      </select>
                    </label>
                  </>
                )}
                {experiment !== "autorubric" && (
                  <label className="space-y-1 text-sm">
                    数据分区
                    <select
                      className={input}
                      value={partition}
                      onChange={(event) => setPartition(event.target.value)}
                    >
                      <option value="">全部</option>
                      <option value="calibration">评委校准</option>
                      <option value="development_discovery">开发发现</option>
                      <option value="development_selection">开发筛选</option>
                      <option value="independent">独立测试</option>
                      <option value="regression">回归</option>
                    </select>
                  </label>
                )}
              </>
            )}
            {experiment === "generation_ab" &&
              generation.map((value, index) => (
                <label key={index} className="space-y-1 text-sm">
                  生成 Prompt {index === 0 ? "A" : "B"}
                  <select
                    className={input}
                    value={value}
                    onChange={(event) =>
                      setGeneration((current) =>
                        index === 0
                          ? [event.target.value, current[1]]
                          : [current[0], event.target.value],
                      )
                    }
                  >
                    <option value="">使用已有问句</option>
                    {options?.generation_versions.map((version) => (
                      <option key={version}>{version}</option>
                    ))}
                  </select>
                </label>
              ))}
            {["judge", "ablation", "generation_ab"].includes(experiment) && (
              <label className="space-y-1 text-sm">
                原样复评次数
                <input
                  className={input}
                  type="number"
                  min={1}
                  max={10}
                  value={repetitions}
                  onChange={(event) =>
                    setRepetitions(Number(event.target.value))
                  }
                />
              </label>
            )}
            <label className="space-y-1 text-sm">
              运行方式
              <select
                className={input}
                value={mode}
                onChange={(event) => {
                  setMode(event.target.value as typeof mode);
                  setConfirmed(false);
                }}
              >
                <option value="dry">离线演练</option>
                {options?.live_available && (
                  <option value="live">真实调用</option>
                )}
              </select>
            </label>
            {mode === "live" && (
              <>
                <label className="space-y-1 text-sm">
                  请求上限
                  <input
                    className={input}
                    type="number"
                    min={1}
                    value={budget}
                    onChange={(event) => setBudget(Number(event.target.value))}
                  />
                </label>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={confirmed}
                    onChange={(event) => setConfirmed(event.target.checked)}
                  />
                  同意发送本轮所选材料并在该预算内调用
                </label>
              </>
            )}
          </div>
          <button
            className={primary + " mt-5"}
            disabled={
              busy ||
              (experiment !== "validation_regression" && !dataset) ||
              (experiment === "ablation" &&
                (!secondJudge || secondJudge === judge)) ||
              (mode === "live" && (!confirmed || budget < 1))
            }
            onClick={() => void start()}
          >
            创建运行
          </button>
        </section>

        <section className={panel + " space-y-4"}>
          <h2 className="font-semibold">评测资产</h2>
          <button
            className={button}
            disabled={busy}
            onClick={() =>
              void execute(async () => {
                const demo = await api.post<Asset>(base + "/datasets/demo");
                await refresh();
                setDataset(demo.id);
              })
            }
          >
            创建合成演练数据
          </button>
          <label className="block space-y-2 text-sm">
            导入数据集 JSON
            <input
              className={input}
              type="file"
              accept=".json,application/json"
              disabled={busy}
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (file)
                  void execute(async () => {
                    const saved = await api.post<Asset>(
                      base + "/datasets",
                      JSON.parse(await file.text()),
                    );
                    await refresh();
                    setDataset(saved.id);
                  });
              }}
            />
          </label>
          <details className="text-sm">
            <summary className="cursor-pointer">
              复制当前评委并修改一条规则
            </summary>
            <div className="mt-3 space-y-2">
              <button
                className={button}
                disabled={busy}
                onClick={() =>
                  void execute(async () => {
                    const asset = await api.get<{
                      title: string;
                      payload: { rules: Record<string, string> };
                    }>(base + "/assets/judge/" + judge);
                    setRubricTitle(asset.title + "（候选）");
                    setChangedRule(focus);
                    setRubricDraft(
                      JSON.stringify(asset.payload.rules, null, 2),
                    );
                  })
                }
              >
                载入规则
              </button>
              {rubricDraft && (
                <>
                  <input
                    className={input}
                    aria-label="评委版本名称"
                    value={rubricTitle}
                    onChange={(event) => setRubricTitle(event.target.value)}
                  />
                  <textarea
                    className={input + " h-44 font-mono"}
                    aria-label="六条规则 JSON"
                    value={rubricDraft}
                    onChange={(event) => setRubricDraft(event.target.value)}
                  />
                  <button
                    className={button}
                    disabled={busy}
                    onClick={() =>
                      void execute(async () => {
                        const saved = await api.post<Asset>(base + "/judges", {
                          title: rubricTitle,
                          parent_id: judge,
                          rules: JSON.parse(rubricDraft),
                        });
                        await refresh();
                        setSecondJudge(saved.id);
                        setFocus(changedRule);
                        setExperiment("ablation");
                        setRubricDraft("");
                      })
                    }
                  >
                    保存候选评委
                  </button>
                </>
              )}
            </div>
          </details>
        </section>
      </div>

      <section className={panel}>
        <h2 className="mb-3 font-semibold">运行记录</h2>
        {runs.length === 0 ? (
          <p className="text-sm text-muted-foreground">暂无运行。</p>
        ) : (
          <div className="max-h-60 divide-y divide-[var(--border)] overflow-auto">
            {runs.map((run) => (
              <button
                key={run.id}
                className="flex w-full flex-wrap justify-between gap-2 px-1 py-3 text-left text-sm"
                onClick={() => tabulate(run.id)}
                aria-current={active === run.id}
              >
                <span>
                  {experiments[run.experiment]} ·{" "}
                  {run.dataset?.title ?? "回归库"}
                </span>
                <span className="text-muted-foreground">
                  {fmt(run.mode)} · {fmt(run.status)} ·{" "}
                  {new Date(run.created_at).toLocaleString()}
                </span>
              </button>
            ))}
          </div>
        )}
      </section>

      {detail && (
        <section className={panel + " space-y-4"}>
          <header className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="font-semibold">
                {experiments[detail.experiment]} · {fmt(detail.status)}
              </h2>
              <p className="mt-1 break-all text-xs text-muted-foreground">
                {detail.id} · {detail.cases} 个案例 · 实际请求{" "}
                {detail.provider_calls}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              {["queued", "running"].includes(detail.status) ? (
                <button
                  className={button}
                  onClick={() =>
                    void execute(async () => {
                      await api.post(base + "/runs/" + detail.id + "/cancel");
                      setStatus("已提交取消");
                    })
                  }
                >
                  取消
                </button>
              ) : (
                <>
                  <button
                    className={button}
                    onClick={() =>
                      void execute(async () => {
                        const html = await api.get<string>(
                          base + "/runs/" + detail.id + "/report",
                          undefined,
                          { rawResponse: true },
                        );
                        const url = URL.createObjectURL(
                          new Blob([html], { type: "text/html" }),
                        );
                        const link = document.createElement("a");
                        link.href = url;
                        link.download =
                          "mindtrace-evaluation-" + detail.id + ".html";
                        link.click();
                        URL.revokeObjectURL(url);
                      })
                    }
                  >
                    导出 HTML
                  </button>
                  <button
                    className={button}
                    onClick={() =>
                      void execute(async () => {
                        const replay = await api.post<Run>(base + "/runs", {
                          operation_id: crypto.randomUUID(),
                          mode: "replay",
                          replay_run_id: detail.id,
                        });
                        tabulate(replay.id);
                      })
                    }
                  >
                    回放
                  </button>
                  {["blocked", "failed", "cancelled"].includes(detail.status) &&
                    detail.mode === "dry" && (
                      <button
                        className={button}
                        onClick={() =>
                          void execute(async () => {
                            const retry = await api.post<Run>(
                              base + "/runs/" + detail.id + "/retry",
                              { operation_id: crypto.randomUUID() },
                            );
                            tabulate(retry.id);
                          })
                        }
                      >
                        重跑失败项
                      </button>
                    )}
                </>
              )}
            </div>
          </header>
          {detail.error && (
            <p className="text-sm" role="alert">
              {detail.error}
            </p>
          )}
          {detail.result?.usage && (
            <p className="text-sm">
              首答校验{" "}
              {ratio(
                detail.result.usage.first_attempt_valid,
                detail.result.usage.first_attempt_count,
              )}
              {" · 最终校验 "}
              {ratio(detail.result.groups_valid, detail.result.groups_planned)}
              {" · 重试 "}
              {detail.result.usage.retries}
              {" · 已知 token "}
              {detail.result.usage.known_total_tokens}
              {" · 用量未知请求 "}
              {detail.result.usage.unknown_usage_calls}
            </p>
          )}
          {detail.result?.scores &&
            Object.keys(detail.result.scores).length > 0 && (
              <div className="overflow-auto">
                <table className="w-full min-w-[39rem] text-left text-sm">
                  <thead className="text-muted-foreground">
                    <tr>
                      {[
                        "版本",
                        "标注命中",
                        "有效覆盖",
                        "共同有效命中",
                        "复评一致",
                        "证据不足",
                      ].map((name) => (
                        <th
                          className="border-b border-[var(--border)] p-2"
                          key={name}
                        >
                          {name}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(detail.result.scores).map(
                      ([arm, score]) => (
                        <tr key={arm}>
                          <th className="p-2">{arm.toUpperCase()}</th>
                          <td>{ratio(score.matched, score.labeled)}</td>
                          <td>{ratio(score.valid, score.planned)}</td>
                          <td>
                            {ratio(
                              score.common_valid_matched,
                              score.common_valid_labeled,
                            )}
                          </td>
                          <td>
                            {ratio(
                              score.repeat_agreed,
                              score.repeat_comparable,
                            )}
                          </td>
                          <td>{score.insufficient}</td>
                        </tr>
                      ),
                    )}
                  </tbody>
                </table>
              </div>
            )}
          {detail.result?.pair_review?.some(
            (row) => row.status !== "agreed",
          ) && (
            <div className="overflow-auto">
              <h3 className="mb-2 font-medium">判定发生变化或需复核</h3>
              <table className="w-full min-w-[35rem] text-left text-sm">
                <thead>
                  <tr className="border-b border-[var(--border)]">
                    {["案例", "规则", "人工预期", "A", "B", "变化"].map(
                      (value) => (
                        <th className="p-2" key={value}>
                          {value}
                        </th>
                      ),
                    )}
                  </tr>
                </thead>
                <tbody>
                  {detail.result.pair_review
                    .filter((row) => row.status !== "agreed")
                    .map((row) => (
                      <tr key={row.case_id + row.trial + row.rule}>
                        <td className="p-2">
                          {row.case_id} · {row.trial}
                        </td>
                        <td>{options?.rules[row.rule] ?? row.rule}</td>
                        <td>{fmt(row.expected ?? undefined)}</td>
                        <td>{fmt(row.verdicts.a)}</td>
                        <td>{fmt(row.verdicts.b)}</td>
                        <td>{comparisonLabels[row.status]}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          )}
          {!blind &&
            detail.result?.generated &&
            detail.result.generated.length > 0 && (
              <div className="space-y-2">
                <h3 className="font-medium">生成问句</h3>
                {detail.result.generated.map((row) => (
                  <div
                    key={row.case_id + row.arm + row.trial}
                    className="rounded-lg bg-muted/40 p-3 text-sm"
                  >
                    <span className="font-medium">
                      {row.case_id} · {row.arm.toUpperCase()} · 第 {row.trial}{" "}
                      次
                    </span>
                    <p>
                      {row.question}
                      {row.accepted === false && "（兜底）"}
                    </p>
                    {row.arm === "a" && (
                      <button
                        className="mt-2 underline"
                        onClick={() =>
                          void execute(async () => {
                            setBlind(
                              await api.get<Blind>(
                                base +
                                  "/runs/" +
                                  detail.id +
                                  "/blind/" +
                                  encodeURIComponent(row.case_id) +
                                  "?trial=" +
                                  row.trial,
                              ),
                            );
                          })
                        }
                      >
                        打开盲审
                      </button>
                    )}
                  </div>
                ))}
                {detail.result.historical_feedback ? (
                  <details>
                    <summary>历史作者反馈</summary>
                    <Json value={detail.result.historical_feedback} />
                  </details>
                ) : null}
              </div>
            )}
          {blind && (
            <div className="space-y-2 rounded-lg border border-[var(--border)] p-3 text-sm">
              <h3 className="font-medium">作者盲审 · {blind.case_id}</h3>
              <p className="whitespace-pre-wrap">{blind.diary}</p>
              {blind.choices.map((question, index) => (
                <p key={index}>
                  {index === 0 ? "左" : "右"} · {question}
                </p>
              ))}
              <select
                className={input}
                value={choice}
                onChange={(event) => setChoice(event.target.value)}
              >
                <option value="left">左边更好</option>
                <option value="right">右边更好</option>
                <option value="tie">差不多</option>
                <option value="both_bad">两个都不好</option>
              </select>
              <input
                className={input}
                aria-label="复核理由"
                placeholder="复核理由"
                value={reason}
                onChange={(event) => setReason(event.target.value)}
              />
              <button
                className={button}
                disabled={busy || !reason.trim()}
                onClick={() =>
                  void execute(async () => {
                    await api.post(base + "/runs/" + detail.id + "/reviews", {
                      case_id: blind.case_id,
                      trial: blind.trial,
                      preference: choice,
                      reason,
                    });
                    setBlind(undefined);
                    setReason("");
                    setStatus("已保存作者复核");
                  })
                }
              >
                保存复核
              </button>
              <button
                className={button + " ml-2"}
                onClick={() => setBlind(undefined)}
              >
                返回对照
              </button>
            </div>
          )}
          {detail.result?.candidates && (
            <details>
              <summary>候选规则及跨事件验证</summary>
              <Json value={detail.result.candidates} />
            </details>
          )}
          {detail.result?.comparison_metrics && (
            <div className="overflow-auto">
              <table className="w-full min-w-[30rem] text-left text-sm">
                <thead>
                  <tr className="border-b border-[var(--border)]">
                    {["规则来源", "偏好命中", "有效覆盖", "左右换序一致"].map(
                      (label) => (
                        <th className="p-2" key={label}>
                          {label}
                        </th>
                      ),
                    )}
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(detail.result.comparison_metrics).map(
                    ([method, row]) => (
                      <tr key={method}>
                        <th className="p-2">
                          {comparisonLabels[method] ?? method}
                        </th>
                        <td>{ratio(row.matched, row.planned)}</td>
                        <td>{ratio(row.valid, row.planned)}</td>
                        <td>{ratio(row.swap_agreed, row.swap_comparable)}</td>
                      </tr>
                    ),
                  )}
                </tbody>
              </table>
            </div>
          )}
          {detail.result?.comparisons && (
            <details>
              <summary>OpenJudge 与人工规则逐题对照</summary>
              <Json value={detail.result.comparisons} />
            </details>
          )}
          {recomputed != null && (
            <details open>
              <summary>按新标签版本重算</summary>
              <Json value={recomputed} />
            </details>
          )}
          {!blind && (
            <>
              <div className="flex items-center justify-between gap-3">
                <h3 className="font-medium">任务记录</h3>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={onlyIssues}
                    onChange={(event) => setOnlyIssues(event.target.checked)}
                  />
                  只看待复核
                </label>
              </div>
              {tasks.length === 0 && (
                <p className="text-sm text-muted-foreground">
                  当前筛选暂无任务。
                </p>
              )}
              {tasks.map((task) => (
                <details
                  key={task.id}
                  className="rounded-lg border border-[var(--border)] p-3"
                >
                  <summary className="cursor-pointer text-sm">
                    {task.payload.case?.id ??
                      task.payload.case_id ??
                      task.stage}{" "}
                    · {task.payload.arm?.toUpperCase() ?? task.stage}
                    {task.payload.group
                      ? " · " +
                        (task.payload.group === "grounding"
                          ? "原文与前提"
                          : "表达与反思")
                      : ""}
                    {" · "}
                    {fmt(task.status)}
                  </summary>
                  <div className="mt-3 space-y-3 text-sm">
                    {task.payload.case && (
                      <>
                        <p className="whitespace-pre-wrap">
                          {task.payload.case.diary}
                        </p>
                        <p className="font-medium">
                          {task.payload.case.question}
                        </p>
                        {task.payload.rules?.map((rule) => (
                          <p key={rule}>
                            {options?.rules[rule] ?? rule}
                            {" · 预期 "}
                            {fmt(task.payload.case?.expected[rule])}
                            {" · 实际 "}
                            {fmt(task.result?.labels?.[rule])}
                          </p>
                        ))}
                        {detail.status === "completed" &&
                          ["judge", "ablation"].includes(detail.experiment) && (
                            <button
                              className={button}
                              onClick={() => {
                                const row = task.payload.case;
                                if (row)
                                  setLabelReview({
                                    caseId: row.id,
                                    labels: JSON.stringify(
                                      row.expected,
                                      null,
                                      2,
                                    ),
                                    reason: "",
                                  });
                              }}
                            >
                              修订人工标签
                            </button>
                          )}
                      </>
                    )}
                    <Json value={task.result} />
                    <button
                      className={button}
                      onClick={() =>
                        void execute(async () => {
                          const rows = await api.get<unknown>(
                            base +
                              "/runs/" +
                              detail.id +
                              "/tasks/" +
                              task.id +
                              "/attempts",
                          );
                          setAttempts((current) => ({
                            ...current,
                            [task.id]: rows,
                          }));
                        })
                      }
                    >
                      查看原始返回和 Trace
                    </button>
                    {attempts[task.id] != null && (
                      <Json value={attempts[task.id]} />
                    )}
                  </div>
                </details>
              ))}
              {labelReview && (
                <div className="space-y-2 rounded-lg border border-[var(--border)] p-3 text-sm">
                  <h3 className="font-medium">
                    人工标签修订 · {labelReview.caseId}
                  </h3>
                  <textarea
                    className={input + " h-36 font-mono"}
                    aria-label="人工标签 JSON"
                    value={labelReview.labels}
                    onChange={(event) =>
                      setLabelReview({
                        ...labelReview,
                        labels: event.target.value,
                      })
                    }
                  />
                  <input
                    className={input}
                    aria-label="修订理由"
                    placeholder="修订理由"
                    value={labelReview.reason}
                    onChange={(event) =>
                      setLabelReview({
                        ...labelReview,
                        reason: event.target.value,
                      })
                    }
                  />
                  <button
                    className={button}
                    disabled={busy || !labelReview.reason.trim()}
                    onClick={() =>
                      void execute(async () => {
                        const revised = await api.post<{
                          dataset_revision_id: string;
                        }>(base + "/runs/" + detail.id + "/reviews", {
                          case_id: labelReview.caseId,
                          expected: JSON.parse(labelReview.labels),
                          reason: labelReview.reason,
                        });
                        setRecomputed(
                          await api.post(
                            base + "/runs/" + detail.id + "/recompute",
                            { dataset_id: revised.dataset_revision_id },
                          ),
                        );
                        setLabelReview(undefined);
                        await refresh();
                      })
                    }
                  >
                    保存新标签并重算
                  </button>
                  <button
                    className={button + " ml-2"}
                    onClick={() => setLabelReview(undefined)}
                  >
                    取消
                  </button>
                </div>
              )}
            </>
          )}
        </section>
      )}
    </main>
  );
}

export default function EvaluationPage() {
  return (
    <AuthGuard>
      <Workbench />
    </AuthGuard>
  );
}
