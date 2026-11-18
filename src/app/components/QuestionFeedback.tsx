"use client";

import { useEffect, useRef, useState } from "react";
import { Check, History, RefreshCw, ThumbsDown, ThumbsUp } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "./ui/popover";
import {
  FeedbackInput,
  guidanceFeedbackApi,
  QuestionFeedback as FeedbackEvent,
} from "@/lib/api-client";

interface Props {
  guidanceId: string;
  questionIndex: number;
  questionText: string;
  events: FeedbackEvent[];
  previous?: FeedbackEvent;
  previousDraft?: string;
  generationMetrics?: FeedbackEvent["metrics"];
  disabled: boolean;
  onBusy: (busy: boolean) => void;
  onSaved: (event: FeedbackEvent) => void;
  onGenerated: (event: FeedbackEvent) => void;
}

const buttonClass =
  "min-h-9 rounded-lg px-3 py-2 text-sm transition-colors hover:bg-[var(--secondary)] disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--primary)]";
const iconClass =
  "inline-flex h-8 w-8 items-center justify-center rounded-md text-[var(--primary)] transition-colors hover:bg-[var(--secondary)] hover:text-[var(--foreground)] aria-pressed:bg-[var(--secondary)] aria-pressed:text-[var(--foreground)] disabled:opacity-40 disabled:cursor-not-allowed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--primary)] [@media(pointer:coarse)]:h-11 [@media(pointer:coarse)]:w-11";

export function QuestionFeedback({
  guidanceId,
  questionIndex,
  questionText,
  events,
  previous,
  previousDraft,
  generationMetrics,
  disabled,
  onBusy,
  onSaved,
  onGenerated,
}: Props) {
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState<FeedbackInput["reason"]>("unspecified");
  const [comment, setComment] = useState("");
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const pending = useRef<FeedbackInput | null>(null);
  const mounted = useRef(true);
  const lock = useRef(false);
  const visibleAt = useRef<number | null>(null);
  const latest = events.findLast((event) => event.request.rating);
  const accepted = latest?.request.rating === "accepted";
  const rejected = latest?.request.rating === "rejected";
  const hasPending =
    !!pending.current || events.some((event) => event.status === "pending");
  const regenerateLabel = hasPending ? "检查上次请求" : "换一个问题";
  const metrics = previous?.metrics ?? generationMetrics;
  const usage = metrics?.usage_summary;
  const detailsLabel = previous ? "查看上一版与比较" : "查看生成详情";
  useEffect(() => {
    mounted.current = true;
    visibleAt.current = performance.now();
    return () => {
      mounted.current = false;
    };
  }, []);

  async function submit(
    action: FeedbackInput["action"],
    rating: FeedbackInput["rating"] = null,
  ) {
    if (lock.current || disabled) return;
    lock.current = true;
    setBusy(true);
    onBusy(true);
    setError("");
    setMessage(
      action === "regenerate" ? "正在根据反馈换一个问法…" : "正在保存反馈…",
    );
    const started = performance.now();
    const savedPending = events.findLast((event) => event.status === "pending");
    const body =
      pending.current ||
      savedPending?.request ||
      ({
        operation_id: crypto.randomUUID(),
        question_index: questionIndex,
        question_text: questionText,
        action,
        rating: action === "regenerate" ? rating : action,
        reason,
        comment,
        visible_elapsed_ms: Math.min(
          86400000,
          Math.round(started - (visibleAt.current ?? started)),
        ),
      } satisfies FeedbackInput);
    pending.current = body;
    try {
      let result = await guidanceFeedbackApi.submit(guidanceId, body);
      while (
        result.status === "pending" &&
        mounted.current &&
        performance.now() - started < 300000
      ) {
        await new Promise((resolve) => setTimeout(resolve, 1500));
        if (!mounted.current) return;
        result = await guidanceFeedbackApi.get(result.id);
      }
      if (!mounted.current) return;
      onSaved(result);
      if (result.status === "pending") {
        setMessage("请求仍在处理，稍后点击可检查同一次请求。");
        return;
      }
      pending.current = null;
      if (result.status === "failed") {
        setMessage("");
        setError(
          result.error_code === "input_changed"
            ? "记录或回答已变化，请刷新后再试。"
            : "这次未生成可用的新问题，原问题和反馈已保留，可以重试。",
        );
        return;
      }
      if (result.action === "regenerate" && result.guidance) {
        const elapsed = Math.min(
          86400000,
          Math.round(performance.now() - started),
        );
        void guidanceFeedbackApi.receipt(result.id, elapsed).catch(() => {});
        onGenerated(result);
      } else {
        setMessage(
          result.action === "accepted" ? "已记录愿意回答。" : "已记录不合适。",
        );
      }
    } catch {
      if (mounted.current) {
        setMessage("");
        setError("连接未完成。重试会核对同一次请求。");
      }
    } finally {
      lock.current = false;
      onBusy(false);
      if (mounted.current) setBusy(false);
    }
  }

  async function compare(choice: NonNullable<FeedbackEvent["comparison"]>) {
    if (!previous || lock.current || disabled) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      const updated = await guidanceFeedbackApi.compare(
        previous.id,
        choice,
        previous.revision,
      );
      if (mounted.current) {
        onSaved(updated);
        setMessage("已保存新旧比较。");
      }
    } catch {
      if (mounted.current) setError("比较保存失败，请刷新后重试。");
    } finally {
      lock.current = false;
      if (mounted.current) setBusy(false);
    }
  }

  return (
    <div aria-label={`第${questionIndex + 1}个问题的反馈`} aria-busy={busy}>
      <div className="flex items-center justify-end gap-1">
        <button
          type="button"
          className={iconClass}
          aria-label="愿意回答"
          title="愿意回答"
          aria-pressed={accepted}
          disabled={busy || disabled || accepted || hasPending}
          onClick={() => submit("accepted")}
        >
          <ThumbsUp className="h-4 w-4" aria-hidden="true" />
        </button>
        <Popover open={feedbackOpen} onOpenChange={setFeedbackOpen}>
          <PopoverTrigger asChild>
            <button
              type="button"
              className={iconClass}
              aria-label="不适合回答"
              title="不适合回答"
              aria-pressed={rejected}
              disabled={busy || disabled || hasPending}
              onClick={() => {
                if (!rejected) void submit("rejected");
              }}
            >
              <ThumbsDown className="h-4 w-4" aria-hidden="true" />
            </button>
          </PopoverTrigger>
          <PopoverContent
            align="start"
            sideOffset={8}
            collisionPadding={16}
            aria-label="补充反馈"
            className="w-72 max-w-[calc(100vw-2rem)] space-y-3 border-[var(--border)] bg-[var(--card)] p-4 text-[var(--foreground)] shadow-lg"
          >
            <label className="block text-sm">
              想调整哪里（可选）
              <select
                className="mt-2 h-10 w-full rounded-md border border-[var(--border)] bg-[var(--muted)] px-2"
                value={reason}
                disabled={busy || hasPending}
                onChange={(event) =>
                  setReason(event.target.value as FeedbackInput["reason"])
                }
              >
                <option value="unspecified">换个角度</option>
                <option value="misunderstood">没理解我的意思</option>
                <option value="unclear">表达太绕</option>
                <option value="no_progress">没有推进思考</option>
              </select>
            </label>
            <details>
              <summary className="cursor-pointer py-1 text-xs text-[var(--muted-foreground)]">
                补充说明（可选）
              </summary>
              <label
                className="sr-only"
                htmlFor={`feedback-comment-${guidanceId}-${questionIndex}`}
              >
                具体想法
              </label>
              <textarea
                id={`feedback-comment-${guidanceId}-${questionIndex}`}
                value={comment}
                maxLength={1000}
                disabled={busy || hasPending}
                onChange={(event) => setComment(event.target.value)}
                className="mt-2 min-h-20 w-full rounded-md border border-[var(--border)] bg-[var(--muted)] p-2 text-sm"
              />
            </details>
            <button
              type="button"
              className={`${buttonClass} w-full bg-[var(--secondary)]`}
              disabled={busy || disabled || hasPending}
              onClick={() => {
                setFeedbackOpen(false);
                void submit("regenerate", "rejected");
              }}
            >
              按反馈换一个
            </button>
          </PopoverContent>
        </Popover>
        <button
          type="button"
          className={iconClass}
          aria-label={regenerateLabel}
          title={regenerateLabel}
          disabled={busy || disabled}
          onClick={() => submit("regenerate")}
        >
          <RefreshCw
            className={`h-4 w-4 ${busy ? "motion-safe:animate-spin" : ""}`}
            aria-hidden="true"
          />
        </button>
        <Popover>
          <PopoverTrigger asChild>
            <button
              type="button"
              className={iconClass}
              aria-label={detailsLabel}
              title={detailsLabel}
            >
              <History className="h-4 w-4" aria-hidden="true" />
            </button>
          </PopoverTrigger>
          <PopoverContent
            align="end"
            sideOffset={8}
            collisionPadding={16}
            aria-label={previous ? "上一版与比较" : "生成详情"}
            className="max-h-[min(28rem,var(--radix-popover-content-available-height))] w-80 max-w-[calc(100vw-2rem)] space-y-3 overflow-y-auto border-[var(--border)] bg-[var(--card)] p-4 text-[var(--foreground)] shadow-lg"
          >
            <p className="text-xs text-[var(--muted-foreground)]">
              {previous ? "本次重生成" : "本组问题生成"}
            </p>
            <dl className="grid grid-cols-2 gap-2 text-sm">
              <dt className="text-[var(--muted-foreground)]">耗时</dt>
              <dd className="text-right">
                {metrics?.elapsed_ms == null
                  ? "暂无记录"
                  : `${(metrics.elapsed_ms / 1000).toFixed(1)} 秒`}
              </dd>
              <dt className="text-[var(--muted-foreground)]">Token 用量</dt>
              <dd className="text-right">
                {!usage
                  ? "暂无记录"
                  : usage.total_tokens === null
                    ? `已知 ${usage.known_total_tokens}，部分未知`
                    : usage.total_tokens}
              </dd>
            </dl>
            {previous && (
              <>
                <p className="text-xs text-[var(--muted-foreground)]">
                  上一版问题
                </p>
                <p className="whitespace-pre-wrap text-sm leading-relaxed">
                  {previous.source_question.text}
                </p>
                {previous.source_question.answer && (
                  <p className="whitespace-pre-wrap text-sm">
                    上一版回答　{previous.source_question.answer}
                  </p>
                )}
                {previousDraft && !previous.source_question.answer && (
                  <p className="whitespace-pre-wrap text-sm">
                    上一版未提交回答　{previousDraft}
                  </p>
                )}
                <div
                  className="grid grid-cols-2 gap-1"
                  role="group"
                  aria-label="新旧问题比较"
                >
                  {(
                    [
                      ["new", "新版更好"],
                      ["old", "上一版更好"],
                      ["tie", "差不多"],
                      ["both_bad", "两个都不好"],
                    ] as const
                  ).map(([choice, label]) => (
                    <button
                      key={choice}
                      type="button"
                      className={`${buttonClass} text-left aria-pressed:bg-[var(--secondary)]`}
                      disabled={busy || disabled}
                      aria-pressed={previous.comparison === choice}
                      onClick={() => compare(choice)}
                    >
                      {previous.comparison === choice && (
                        <Check
                          className="mr-1 inline h-3 w-3"
                          aria-hidden="true"
                        />
                      )}
                      {label}
                    </button>
                  ))}
                </div>
              </>
            )}
          </PopoverContent>
        </Popover>
      </div>
      <p
        role="status"
        aria-live="polite"
        className={
          busy || hasPending
            ? "mt-1 text-xs text-[var(--muted-foreground)]"
            : "sr-only"
        }
      >
        {message}
      </p>
      {error && (
        <p role="alert" className="mt-1 text-sm text-[var(--destructive)]">
          {error}
        </p>
      )}
    </div>
  );
}
