"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import {
  ArrowLeft,
  Lightbulb,
  MessageCircle,
  Sparkles,
  History,
  ChevronRight,
  Edit3,
  Save,
  X,
  Trash2,
} from "lucide-react";
import { AuthGuard } from "@/app/components/AuthGuard";
import {
  recordsApi,
  thinkGuidanceApi,
  echoApi,
  authApi,
  aiApi,
  guidanceFeedbackApi,
  QuestionFeedback as FeedbackEvent,
} from "@/lib/api-client";
import { QuestionFeedback } from "@/app/components/QuestionFeedback";
import { showError } from "@/lib/toast-utils";
import { handleEditorKeyDown } from "@/lib/text-editor";
import { getDraftKey, loadDraft } from "@/lib/draft";
import { useDraftPersistence } from "@/lib/use-draft-persistence";
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogFooter,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogAction,
  AlertDialogCancel,
} from "@/app/components/ui/alert-dialog";

interface RecordData {
  id: string;
  revision: number;
  title: string;
  content: string;
  record_date: string;
  keywords: string[];
  created_at: string;
}

interface Guidance {
  id: string;
  questions: Array<{
    id?: string;
    text: string;
    style: string;
    answer?: string;
    follow_up?: string;
    generation_metrics?: FeedbackEvent["metrics"];
  }>;
  insight_summary: {
    mirror: string;
    blind_spot: string;
    thread: string;
    thinker_echo?: any;
  } | null;
  status: string;
}

export default function RecordDetailPage() {
  const params = useParams();
  return (
    <RecordDetailContent
      key={params.id as string}
      recordId={params.id as string}
    />
  );
}

function RecordDetailContent({ recordId }: { recordId: string }) {
  const router = useRouter();

  const [record, setRecord] = useState<RecordData | null>(null);
  const [guidance, setGuidance] = useState<Guidance | null>(null);
  const [feedbackEvents, setFeedbackEvents] = useState<FeedbackEvent[]>([]);
  const [feedbackBusy, setFeedbackBusy] = useState(false);
  const [previousDrafts, setPreviousDrafts] = useState<Record<string, string>>(
    {},
  );
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [answerInputs, setAnswerInputs] = useState<Record<number, string>>({});
  const [submittingAnswer, setSubmittingAnswer] = useState<number | null>(null);
  const [followingUp, setFollowingUp] = useState(false);
  const [summarizing, setSummarizing] = useState(false);
  const [echo, setEcho] = useState<any>(null);
  const [echoLoading, setEchoLoading] = useState(false);

  // 编辑状态
  const [isEditing, setIsEditing] = useState(false);
  const [editTitle, setEditTitle] = useState("");
  const [editContent, setEditContent] = useState("");
  const [editDate, setEditDate] = useState("");
  const [editRevision, setEditRevision] = useState(0);
  const [savingEdit, setSavingEdit] = useState(false);
  const [hasEditConflict, setHasEditConflict] = useState(false);
  const [conflictRecord, setConflictRecord] = useState<RecordData | null>(null);
  const [conflictLoading, setConflictLoading] = useState(false);
  const [conflictDeleted, setConflictDeleted] = useState(false);
  const editing = useRef(false);
  const editPending = useRef(false);
  const [draftKey] = useState(() => getDraftKey(recordId));
  const restored = useRef(false);
  const [draftRestored, setDraftRestored] = useState(false);
  const editDraft = useDraftPersistence(
    draftKey,
    isEditing
      ? {
          title: editTitle,
          content: editContent,
          recordDate: editDate,
          revision: editRevision,
          savedAt: 0,
        }
      : null,
  );
  const discardEditDraft = () => {
    const cleared = editDraft.discard();
    if (!cleared) showError("本地草稿未能清除，请检查浏览器存储后再放弃。");
    if (cleared) setDraftRestored(false);
    return cleared;
  };

  // 删除状态
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);

  // 相邻记录导航
  const [neighbors, setNeighbors] = useState<{
    prev: { id: string; title: string } | null;
    next: { id: string; title: string } | null;
  } | null>(null);

  const loadVersion = useRef(0);
  const currentRecordId = useRef(recordId);

  // B2：loadData 支持保留未提交草稿模式（提交答案后刷新时不清掉其他输入框的草稿）
  const loadData = useCallback(
    async (preserveDrafts = false) => {
      if (currentRecordId.current !== recordId) return;
      const version = ++loadVersion.current;
      try {
        const [rec, guidances, echos, nb, feedback] = await Promise.all([
          recordsApi.get(recordId),
          thinkGuidanceApi.listByRecord(recordId),
          echoApi.listByRecord(recordId),
          recordsApi.neighbors(recordId),
          guidanceFeedbackApi.listByRecord(recordId).catch(() => []),
        ]);
        if (
          version !== loadVersion.current ||
          currentRecordId.current !== recordId
        )
          return;
        setRecord(rec);
        if (!restored.current) {
          restored.current = true;
          const draft = loadDraft(draftKey);
          if (draft && draft.revision !== undefined) {
            editing.current = true;
            setEditTitle(draft.title);
            setEditContent(draft.content);
            setEditDate(draft.recordDate);
            setEditRevision(draft.revision);
            setIsEditing(true);
            setDraftRestored(true);
            if (draft.revision !== rec.revision) {
              setHasEditConflict(true);
              setConflictRecord(rec);
            }
          }
        }
        if (!editing.current) {
          setEditTitle(rec.title || "");
          setEditContent(rec.content);
          setEditDate(rec.record_date || "");
        }
        const g = guidances[0] || null;
        setGuidance(g);
        setFeedbackEvents(feedback);
        setAnswerInputs((prev) => {
          const inputs: Record<number, string> = {};
          g?.questions.forEach((q: any, i: number) => {
            inputs[i] = q.answer || (preserveDrafts ? prev[i] || "" : "");
          });
          return inputs;
        });
        setEcho(echos[0] || null);
        setNeighbors(nb);
      } catch (err: any) {
        if (
          version !== loadVersion.current ||
          currentRecordId.current !== recordId
        )
          return;
        const draft = loadDraft(draftKey);
        if (err?.status === 404 && draft?.revision !== undefined) {
          restored.current = true;
          editing.current = true;
          setRecord({
            id: recordId,
            title: draft.title,
            content: draft.content,
            record_date: draft.recordDate,
            revision: draft.revision,
            keywords: [],
            created_at: "",
          });
          setEditTitle(draft.title);
          setEditContent(draft.content);
          setEditDate(draft.recordDate);
          setEditRevision(draft.revision);
          setIsEditing(true);
          setDraftRestored(true);
          setHasEditConflict(true);
          setConflictDeleted(true);
        } else showError("加载记录失败，请检查网络连接");
      } finally {
        if (version === loadVersion.current) setLoading(false);
      }
    },
    [recordId, draftKey],
  );

  useEffect(() => {
    currentRecordId.current = recordId;
    loadData();
    return () => {
      currentRecordId.current = "";
    };
  }, [loadData, recordId]);

  const handleGenerate = useCallback(
    async (silent = false) => {
      setGenerating(true);
      try {
        await aiApi.generateQuestions(recordId);
        await loadData();
      } catch (err: any) {
        if (!silent) showError(err?.data?.detail || "AI 生成失败，请稍后重试");
      } finally {
        setGenerating(false);
      }
    },
    [recordId, loadData],
  );

  const autoTriggered = useRef(false);
  useEffect(() => {
    if (loading || autoTriggered.current) return;
    if (new URLSearchParams(window.location.search).get("auto") !== "1") return;
    if (guidance && guidance.questions.length > 0) return;
    autoTriggered.current = true;
    (async () => {
      try {
        const me = await authApi.me();
        if (me?.preferences?.auto_guidance !== true) return;
        if (currentRecordId.current === recordId) await handleGenerate(true);
      } catch {
        /* 自动生成失败不打断阅读 */
      }
    })();
  }, [loading, guidance, recordId, handleGenerate]);

  const handleAnswer = async (questionIndex: number) => {
    if (!guidance || !answerInputs[questionIndex]?.trim()) return;
    setSubmittingAnswer(questionIndex);
    try {
      await thinkGuidanceApi.answer(
        guidance.id,
        questionIndex,
        answerInputs[questionIndex].trim(),
      );
      await loadData(true); // 保留其他输入框中未提交的草稿
    } catch (err) {
      showError("提交失败，请重试");
    } finally {
      setSubmittingAnswer(null);
    }
  };

  const handleFollowUp = async () => {
    if (!guidance || feedbackBusy || followingUp || summarizing) return;
    setFollowingUp(true);
    try {
      await aiApi.analyzeAnswer(guidance.id, "follow_up");
      await loadData(true);
    } catch (err: any) {
      showError(err?.data?.detail || "追问生成失败，请重试");
    } finally {
      setFollowingUp(false);
    }
  };

  const handleSummarize = async () => {
    if (!guidance || feedbackBusy || followingUp || summarizing) return;
    setSummarizing(true);
    try {
      await aiApi.analyzeAnswer(guidance.id, "summarize");
      await loadData(true);
    } catch (err: any) {
      showError(err?.data?.detail || "洞察总结生成失败，请重试");
    } finally {
      setSummarizing(false);
    }
  };

  const handleEcho = async () => {
    setEchoLoading(true);
    try {
      const result = await echoApi.generate(recordId);
      if (currentRecordId.current === recordId) setEcho(result);
    } catch (err) {
      showError("回响生成失败，请稍后重试");
    } finally {
      setEchoLoading(false);
    }
  };
  const handleDelete = async () => {
    if (deleting) return;
    setDeleting(true);
    try {
      await recordsApi.delete(recordId);
      discardEditDraft();
      router.push("/"); // 记录已删除，返回首页
    } catch (err) {
      showError("删除失败，请重试");
      setDeleteOpen(false);
      setDeleting(false);
    }
  };

  const handleStartEdit = () => {
    if (record) {
      editing.current = true;
      editDraft.resume();
      setEditRevision(record.revision);
      setHasEditConflict(false);
      setConflictRecord(null);
      setConflictDeleted(false);
      setEditTitle(record.title || "");
      setEditContent(record.content);
      setEditDate(record.record_date || "");
      setIsEditing(true);
    }
  };

  const loadConflictRecord = async () => {
    setHasEditConflict(true);
    setConflictRecord(null);
    setConflictLoading(true);
    try {
      const latest = await recordsApi.get(recordId);
      if (currentRecordId.current === recordId) setConflictRecord(latest);
    } catch (err: any) {
      if (currentRecordId.current !== recordId) return;
      if (err?.status === 404) setConflictDeleted(true);
      else showError("获取服务器版本失败，本地编辑仍保留，请重试");
    } finally {
      if (currentRecordId.current === recordId) setConflictLoading(false);
    }
  };

  const handleSaveEdit = async () => {
    if (!record || editPending.current || hasEditConflict) return;
    if (!editContent.trim()) {
      showError("记录正文不能为空");
      return;
    }
    const hasChanged =
      editContent !== record.content ||
      editTitle !== (record.title || "") ||
      editDate !== (record.record_date || "");
    if (!hasChanged) {
      discardEditDraft();
      editing.current = false;
      setIsEditing(false);
      return;
    }

    const clearGuidance = hasGuidance
      ? window.confirm(
          "保存后，这条记录及引用它的回响都会失效，需要重新生成。\n\n是否同时清空这条记录的思考引导？点击「确定」清空引导，点击「取消」仅保留引导。",
        )
      : false;

    editPending.current = true;
    setSavingEdit(true);
    try {
      await recordsApi.update(
        record.id,
        {
          revision: editRevision,
          title: editTitle,
          content: editContent,
          ...(editDate !== (record.record_date || "")
            ? { record_date: editDate }
            : {}),
        },
        clearGuidance,
      );
      if (currentRecordId.current !== recordId) return;
      discardEditDraft();
      editing.current = false;
      setIsEditing(false);
      await loadData();
    } catch (err: any) {
      if (currentRecordId.current !== recordId) return;
      if (err?.status === 409) {
        showError("记录已在其他页面修改，本地编辑已保留，请先核对服务器版本");
        await loadConflictRecord();
      } else if (err?.status === 404) {
        setHasEditConflict(true);
        setConflictDeleted(true);
      } else showError("保存失败，本地编辑已保留，请重试");
    } finally {
      editPending.current = false;
      if (currentRecordId.current === recordId) setSavingEdit(false);
    }
  };

  if (loading) {
    return (
      <AuthGuard>
        <div className="min-h-screen bg-[var(--background)] flex items-center justify-center">
          <div className="animate-pulse text-[var(--muted-foreground)]">
            加载中...
          </div>
        </div>
      </AuthGuard>
    );
  }

  if (!record) {
    return (
      <AuthGuard>
        <div className="min-h-screen bg-[var(--background)] flex items-center justify-center">
          <div className="text-[var(--muted-foreground)]">记录不存在</div>
        </div>
      </AuthGuard>
    );
  }

  const hasGuidance = guidance && guidance.questions.length > 0;
  const hasAnswered =
    guidance?.status === "answered" || guidance?.status === "summarized";
  const hasPendingFollowUp = guidance?.questions.some(
    (q) => q.answer && !q.follow_up,
  );
  const pendingFollowUpCount =
    guidance?.questions.filter((q) => q.answer && !q.follow_up).length || 0;

  return (
    <AuthGuard>
      <div className="min-h-screen bg-[var(--background)]">
        <header className="sticky top-0 z-10 bg-[var(--background)]/80 backdrop-blur-sm border-b border-[var(--border)]">
          <div className="max-w-2xl mx-auto px-4 h-14 flex items-center justify-between">
            <button
              onClick={() => {
                if (isEditing && !window.confirm("编辑尚未提交，确定离开吗？"))
                  return;
                editDraft.flush();
                router.push("/");
              }}
              className="flex items-center gap-1.5 text-[var(--muted-foreground)] hover:text-[var(--foreground)] transition-colors"
            >
              <ArrowLeft className="w-4 h-4" />
              <span className="text-sm">返回</span>
            </button>
            <div className="flex items-center gap-2">
              {!isEditing && (
                <>
                  <button
                    onClick={handleStartEdit}
                    title="编辑记录"
                    className="p-2 rounded-lg text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:bg-[var(--secondary)]/50 transition-all"
                  >
                    <Edit3 className="w-4 h-4" />
                  </button>
                  <button
                    onClick={() => setDeleteOpen(true)}
                    className="p-2 rounded-lg text-[var(--muted-foreground)] hover:text-red-500 hover:bg-red-50 transition-all"
                    title="删除记录"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </>
              )}
              <span className="text-xs text-[var(--muted-foreground)]">
                {conflictDeleted
                  ? "已删除记录的本地草稿"
                  : record.record_date
                    ? `${record.record_date} ${new Date(record.created_at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}`
                    : new Date(record.created_at).toLocaleString("zh-CN")}
              </span>
            </div>
          </div>
        </header>

        {/* 删除确认弹窗（二次确认，防误删） */}
        <AlertDialog open={deleteOpen} onOpenChange={setDeleteOpen}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>删除这条记录？</AlertDialogTitle>
              <AlertDialogDescription>
                将永久删除这条记录及其思考引导、回响，此操作不可恢复。
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel disabled={deleting}>取消</AlertDialogCancel>
              <AlertDialogAction
                onClick={(e) => {
                  e.preventDefault(); // 手动控制关闭，失败时弹窗保留
                  handleDelete();
                }}
                disabled={deleting}
                className="bg-red-500 text-white hover:bg-red-600"
              >
                {deleting ? "删除中..." : "确认删除"}
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>

        <div className="max-w-2xl mx-auto px-4 py-8 space-y-8">
          {/* 记录正文 / 编辑模式 */}
          {isEditing ? (
            <div className="space-y-4">
              {draftRestored && (
                <p
                  role="status"
                  className="text-sm text-[var(--muted-foreground)]"
                >
                  已恢复此记录的未提交编辑，请核对后保存。
                </p>
              )}
              {editDraft.status && (
                <p
                  role="status"
                  className="text-xs text-[var(--muted-foreground)]"
                >
                  {editDraft.status}
                </p>
              )}
              <p className="text-xs text-[var(--muted-foreground)]">
                保存后，这条记录及引用它的回响会失效，可重新生成。
              </p>
              {hasEditConflict && (
                <div
                  role="alert"
                  className="space-y-3 rounded-xl border border-[var(--border)] bg-[var(--secondary)]/60 p-4"
                >
                  <p>
                    {conflictDeleted
                      ? "记录已删除。本地编辑仍保留，请复制需要保留的文字。"
                      : "服务器记录已变化。本地编辑仍保留在下方，核对后再决定如何保存。"}
                  </p>
                  {conflictLoading && (
                    <p role="status">正在获取服务器版本...</p>
                  )}
                  {conflictRecord && (
                    <>
                      <p className="font-medium">服务器最新版本</p>
                      <p>
                        {conflictRecord.title || "无标题"} ·{" "}
                        {conflictRecord.record_date}
                      </p>
                      <p className="whitespace-pre-wrap max-h-64 overflow-auto">
                        {conflictRecord.content}
                      </p>
                      <button
                        className="text-sm text-[var(--primary)]"
                        onClick={() => {
                          setRecord(conflictRecord);
                          setEditRevision(conflictRecord.revision);
                          setHasEditConflict(false);
                        }}
                      >
                        已核对，保留我的编辑继续保存
                      </button>
                      <button
                        className="block text-sm text-[var(--muted-foreground)]"
                        onClick={() => {
                          if (!discardEditDraft()) return;
                          editing.current = false;
                          setIsEditing(false);
                          setHasEditConflict(false);
                          setRecord(conflictRecord);
                          void loadData();
                        }}
                      >
                        放弃本地编辑，采用服务器版本
                      </button>
                    </>
                  )}
                  {!conflictRecord && !conflictDeleted && (
                    <button
                      disabled={conflictLoading}
                      onClick={loadConflictRecord}
                      className="text-sm text-[var(--primary)]"
                    >
                      重新获取服务器版本
                    </button>
                  )}
                </div>
              )}
              <input
                disabled={savingEdit}
                type="text"
                value={editTitle}
                onChange={(e) => setEditTitle(e.target.value)}
                placeholder="标题（可选）"
                className="w-full bg-transparent text-2xl font-semibold text-[var(--foreground)] placeholder:text-[var(--muted-foreground)]/30 outline-none"
              />
              <textarea
                disabled={savingEdit}
                value={editContent}
                onChange={(e) => setEditContent(e.target.value)}
                onKeyDown={(e) =>
                  handleEditorKeyDown(e, editContent, setEditContent)
                }
                className="w-full min-h-[40vh] bg-transparent text-[var(--foreground)] text-lg leading-relaxed resize-none outline-none"
              />
              <div className="text-right text-xs text-[var(--muted-foreground)]/45 -mt-2">
                共 {editContent.length} 字
              </div>
              <div className="flex gap-2">
                <button
                  onClick={handleSaveEdit}
                  disabled={savingEdit || hasEditConflict}
                  className="flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-medium bg-[var(--primary)] text-white hover:opacity-90 transition-all"
                >
                  <Save className="w-4 h-4" />
                  {savingEdit ? "保存中..." : "保存"}
                </button>
                <button
                  disabled={savingEdit}
                  onClick={() => {
                    if (!discardEditDraft()) return;
                    editing.current = false;
                    setIsEditing(false);
                    if (conflictDeleted) {
                      setRecord(null);
                      router.push("/");
                    }
                  }}
                  className="flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm text-[var(--muted-foreground)] hover:text-[var(--foreground)] transition-all"
                >
                  <X className="w-4 h-4" />
                  取消
                </button>
              </div>
            </div>
          ) : (
            <article className="space-y-3">
              {record.title && (
                <h1 className="text-[26px] font-semibold text-[var(--foreground)] leading-tight">
                  {record.title}
                </h1>
              )}
              <p className="text-[var(--foreground)] text-[18px] leading-loose whitespace-pre-wrap">
                {record.content}
              </p>
            </article>
          )}
          <hr className="border-[var(--timeline-color)]" />

          {/* 思考引导（非编辑模式） */}
          {!isEditing && (
            <section>
              <div className="flex items-center gap-2 mb-4">
                <Lightbulb className="w-5 h-5 text-[var(--primary)]" />
                <h2 className="text-base font-semibold text-[var(--foreground)]">
                  思考引导
                </h2>
              </div>

              {!hasGuidance ? (
                <button
                  onClick={() => handleGenerate()}
                  disabled={generating}
                  className="w-full py-3 rounded-xl border-2 border-dashed border-[var(--border)] text-[var(--muted-foreground)] hover:text-[var(--primary)] hover:border-[var(--primary)] transition-all text-sm disabled:opacity-50"
                >
                  {generating ? (
                    <span className="flex items-center justify-center gap-2">
                      <Sparkles className="w-4 h-4 animate-pulse" />
                      正在生成思考引导...
                    </span>
                  ) : (
                    <span className="flex items-center justify-center gap-2">
                      <Sparkles className="w-4 h-4" />
                      生成思考引导
                    </span>
                  )}
                </button>
              ) : (
                <div className="space-y-4">
                  {guidance.questions.map((q, i) => (
                    <div key={`${guidance.id}:${i}`} className="space-y-3">
                      <div className="bg-[var(--card)] [--input-background:var(--muted)] rounded-[10px] p-5 border border-[var(--border)] space-y-3">
                        <p
                          id={`guidance-question-${i}`}
                          tabIndex={-1}
                          className="text-[var(--foreground)] font-medium leading-relaxed"
                        >
                          {i === 0 ? "💡 " : "↳ "}
                          {q.text}
                        </p>
                        {q.answer ? (
                          <div className="bg-[var(--secondary)]/50 rounded-lg p-3 text-sm text-[var(--foreground)] leading-relaxed">
                            <span className="text-[var(--muted-foreground)]">
                              你的回答：
                            </span>
                            {q.answer}
                          </div>
                        ) : (
                          <div className="space-y-2">
                            {/* B3：有草稿未提交时给视觉提示，避免遗忘 */}
                            {answerInputs[i]?.trim() && (
                              <div className="flex items-center justify-end">
                                <span className="text-[10px] text-amber-600/90 flex items-center gap-1">
                                  <span className="w-1.5 h-1.5 rounded-full bg-amber-500 inline-block" />
                                  未提交
                                </span>
                              </div>
                            )}
                            <textarea
                              disabled={feedbackBusy}
                              value={answerInputs[i] || ""}
                              onChange={(e) =>
                                setAnswerInputs((prev) => ({
                                  ...prev,
                                  [i]: e.target.value,
                                }))
                              }
                              placeholder="写下你的思考..."
                              className={`w-full bg-[var(--input-background)] rounded-lg p-3 text-sm text-[var(--foreground)] placeholder:text-[var(--muted-foreground)]/50 resize-none outline-none border min-h-[60px] ${
                                answerInputs[i]?.trim()
                                  ? "border-amber-400/50 focus:border-amber-400/70"
                                  : "border-transparent focus:border-[var(--primary)]/30"
                              }`}
                            />
                          </div>
                        )}
                        <div className="flex items-center gap-2">
                          {!q.answer && (
                            <button
                              onClick={() => handleAnswer(i)}
                              disabled={
                                !answerInputs[i]?.trim() ||
                                feedbackBusy ||
                                submittingAnswer === i
                              }
                              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-[var(--primary)] text-white hover:opacity-90 disabled:opacity-40 transition-all"
                            >
                              <MessageCircle className="w-3.5 h-3.5" />
                              {submittingAnswer === i ? "提交中..." : "回答"}
                            </button>
                          )}
                          <div className="ml-auto min-w-0">
                            <QuestionFeedback
                              guidanceId={guidance.id}
                              questionIndex={i}
                              questionText={q.text}
                              generationMetrics={q.generation_metrics}
                              events={feedbackEvents.filter(
                                (event) =>
                                  event.source_question.id ===
                                  (q.id || `${guidance.id}:${i}`),
                              )}
                              previous={feedbackEvents.find(
                                (event) =>
                                  event.result_question?.id === q.id && !!q.id,
                              )}
                              previousDraft={
                                previousDrafts[
                                  feedbackEvents.find(
                                    (event) =>
                                      event.result_question?.id === q.id &&
                                      !!q.id,
                                  )?.id || ""
                                ]
                              }
                              disabled={
                                feedbackBusy ||
                                generating ||
                                followingUp ||
                                summarizing ||
                                submittingAnswer !== null
                              }
                              onBusy={setFeedbackBusy}
                              onSaved={(event) =>
                                setFeedbackEvents((previous) => [
                                  ...previous.filter(
                                    (item) => item.id !== event.id,
                                  ),
                                  event,
                                ])
                              }
                              onGenerated={(event) => {
                                if (
                                  currentRecordId.current !== recordId ||
                                  !event.guidance
                                )
                                  return;
                                ++loadVersion.current;
                                setPreviousDrafts((previous) => ({
                                  ...previous,
                                  [event.id]: answerInputs[i] || "",
                                }));
                                setGuidance(event.guidance);
                                setAnswerInputs((previous) =>
                                  Object.fromEntries(
                                    event.guidance.questions.map(
                                      (
                                        question: Guidance["questions"][number],
                                        index: number,
                                      ) => [
                                        index,
                                        question.answer ||
                                          (index === i
                                            ? ""
                                            : previous[index] || ""),
                                      ],
                                    ),
                                  ),
                                );
                                requestAnimationFrame(() =>
                                  document
                                    .getElementById(`guidance-question-${i}`)
                                    ?.focus(),
                                );
                              }}
                            />
                          </div>
                        </div>
                      </div>
                      {q.follow_up && (
                        <div className="ml-6 bg-[var(--accent)]/10 rounded-[10px] p-5 border border-[var(--accent)]/20 space-y-1">
                          <p className="text-xs text-[var(--primary)] font-medium">
                            AI 追问
                          </p>
                          <p className="text-sm text-[var(--foreground)] leading-relaxed">
                            {q.follow_up}
                          </p>
                        </div>
                      )}
                    </div>
                  ))}

                  {hasAnswered && guidance.status !== "summarized" && (
                    <div className="space-y-2">
                      {hasPendingFollowUp && (
                        <button
                          onClick={handleFollowUp}
                          disabled={followingUp || summarizing || feedbackBusy}
                          className="w-full py-3 rounded-xl border border-[var(--accent)]/50 text-[var(--primary)] hover:bg-[var(--accent)]/10 transition-all text-sm disabled:opacity-50 flex items-center justify-center gap-2"
                        >
                          <ChevronRight className="w-4 h-4" />
                          {followingUp
                            ? "正在追问..."
                            : pendingFollowUpCount > 1
                              ? `继续追问（还有 ${pendingFollowUpCount} 个问题可追问）`
                              : "继续追问"}
                        </button>
                      )}
                      <button
                        onClick={handleSummarize}
                        disabled={summarizing || followingUp || feedbackBusy}
                        className="w-full py-3 rounded-xl border border-[var(--primary)]/30 text-[var(--primary)] hover:bg-[var(--primary)]/5 transition-all text-sm disabled:opacity-50 flex items-center justify-center gap-2"
                      >
                        <Sparkles className="w-4 h-4" />
                        {summarizing ? "正在生成洞察总结..." : "获得洞察总结"}
                      </button>
                    </div>
                  )}

                  {guidance.insight_summary && (
                    <div className="bg-gradient-to-br from-[var(--accent)]/10 to-[var(--secondary)]/10 rounded-[10px] p-5 border border-[var(--accent)]/30 space-y-4">
                      <h3 className="text-sm font-semibold text-[var(--primary)] flex items-center gap-2">
                        <Sparkles className="w-4 h-4" />
                        洞察总结
                      </h3>
                      {guidance.insight_summary.mirror && (
                        <div className="space-y-1">
                          <p className="text-xs text-[var(--muted-foreground)]">
                            🪞 我看见
                          </p>
                          <p className="text-sm text-[var(--foreground)] leading-relaxed">
                            {guidance.insight_summary.mirror}
                          </p>
                        </div>
                      )}
                      {guidance.insight_summary.blind_spot && (
                        <div className="space-y-1">
                          <p className="text-xs text-[var(--muted-foreground)]">
                            🔍 可能没注意到的
                          </p>
                          <p className="text-sm text-[var(--foreground)] leading-relaxed">
                            {guidance.insight_summary.blind_spot}
                          </p>
                        </div>
                      )}
                      {guidance.insight_summary.thread && (
                        <div className="space-y-1">
                          <p className="text-xs text-[var(--muted-foreground)]">
                            🧵 值得继续想的问题
                          </p>
                          <p className="text-sm text-[var(--foreground)] leading-relaxed">
                            {guidance.insight_summary.thread}
                          </p>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </section>
          )}

          {/* 回响（非编辑模式） */}
          {!isEditing && (
            <section>
              <div className="flex items-center gap-2 mb-4">
                <History className="w-5 h-5 text-[var(--primary)]" />
                <h2 className="text-base font-semibold text-[var(--foreground)]">
                  回响
                </h2>
              </div>
              {echo ? (
                echo.empty ? (
                  /* 空态：解释性文案，不落库 */
                  <div className="rounded-[10px] p-5 border border-[var(--border)] bg-[var(--secondary)]/30">
                    <p className="text-xs text-[var(--muted-foreground)]">
                      🪞 时光回响
                    </p>
                    <p className="text-sm text-[var(--muted-foreground)] leading-relaxed mt-1">
                      {echo.message}
                    </p>
                  </div>
                ) : (
                  /* 有回响：一次定终身，不提供重新生成入口（Q7c） */
                  <div className="bg-gradient-to-br from-[var(--accent)]/10 to-[var(--secondary)]/10 rounded-[10px] p-5 border border-[var(--accent)]/30 space-y-4">
                    {echo.echo_content && (
                      <div className="space-y-1">
                        <p className="text-xs text-[var(--muted-foreground)]">
                          🪞 AI 提出的联系
                        </p>
                        <p className="text-sm text-[var(--foreground)] leading-relaxed">
                          {echo.echo_content}
                        </p>
                      </div>
                    )}
                    <div className="border-t border-[var(--accent)]/20 pt-3 space-y-3">
                      <p className="text-xs text-[var(--muted-foreground)]">
                        历史原文片段 · 可打开核对
                      </p>
                      {echo.history_snippets?.some(
                        (source: any) =>
                          source.verified === true &&
                          source.record_id &&
                          source.excerpt,
                      ) ? (
                        echo.history_snippets
                          .filter(
                            (source: any) =>
                              source.verified === true &&
                              source.record_id &&
                              source.excerpt,
                          )
                          .map((source: any) => (
                            <div key={source.record_id} className="space-y-1">
                              <Link
                                href={`/record/${encodeURIComponent(source.record_id)}`}
                                className="text-sm text-[var(--primary)] underline"
                              >
                                {source.date} · {source.title || "查看原记录"}
                              </Link>
                              <blockquote className="text-sm whitespace-pre-wrap text-[var(--muted-foreground)]">
                                {source.excerpt}
                              </blockquote>
                            </div>
                          ))
                      ) : (
                        <p className="text-xs text-[var(--muted-foreground)]">
                          暂无可核对的历史原文。
                        </p>
                      )}
                    </div>
                  </div>
                )
              ) : (
                <button
                  onClick={handleEcho}
                  disabled={echoLoading}
                  className="w-full py-3 rounded-xl border-2 border-dashed border-[var(--border)] text-[var(--muted-foreground)] hover:text-[var(--primary)] hover:border-[var(--primary)] transition-all text-sm disabled:opacity-50 flex items-center justify-center gap-2"
                >
                  {echoLoading ? (
                    <>
                      <span className="animate-pulse">🔔</span>
                      正在寻找时空中的回响...
                    </>
                  ) : (
                    <>
                      <span>🔔</span>查看回响
                    </>
                  )}
                </button>
              )}
            </section>
          )}

          {/* 上一篇 / 下一篇 导航 */}
          {!isEditing && neighbors && (neighbors.prev || neighbors.next) && (
            <div className="flex items-center justify-between gap-3 pt-2">
              {neighbors.prev ? (
                <button
                  onClick={() => router.push(`/record/${neighbors.prev!.id}`)}
                  className="flex-1 text-left px-4 py-3 rounded-xl border border-[var(--border)] bg-white/50 dark:bg-[var(--card)]/50
                    hover:border-[var(--primary)]/30 hover:bg-white dark:bg-[var(--card)] dark:hover:bg-[var(--card)] transition-all group"
                >
                  <p className="text-[11px] text-[var(--muted-foreground)]/50 mb-0.5">
                    ← 上一篇
                  </p>
                  <p className="text-sm text-[var(--foreground)]/80 truncate group-hover:text-[var(--foreground)]">
                    {neighbors.prev.title || "无标题记录"}
                  </p>
                </button>
              ) : (
                <div className="flex-1" />
              )}
              {neighbors.next ? (
                <button
                  onClick={() => router.push(`/record/${neighbors.next!.id}`)}
                  className="flex-1 text-right px-4 py-3 rounded-xl border border-[var(--border)] bg-white/50 dark:bg-[var(--card)]/50
                    hover:border-[var(--primary)]/30 hover:bg-white dark:bg-[var(--card)] dark:hover:bg-[var(--card)] transition-all group"
                >
                  <p className="text-[11px] text-[var(--muted-foreground)]/50 mb-0.5">
                    下一篇 →
                  </p>
                  <p className="text-sm text-[var(--foreground)]/80 truncate group-hover:text-[var(--foreground)]">
                    {neighbors.next.title || "无标题记录"}
                  </p>
                </button>
              ) : (
                <div className="flex-1" />
              )}
            </div>
          )}
        </div>
      </div>
    </AuthGuard>
  );
}
