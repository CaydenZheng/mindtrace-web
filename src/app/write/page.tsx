"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { useRouter } from "next/navigation";
import { ArrowLeft, Send, Calendar } from "lucide-react";
import { AuthGuard } from "@/app/components/AuthGuard";
import { recordsApi } from "@/lib/api-client";
import { showError } from "@/lib/toast-utils";
import { handleEditorKeyDown, trimBlankLines } from "@/lib/text-editor";
import { useDraftPersistence } from "@/lib/use-draft-persistence";
import { getDraftKey, loadDraft, clearLegacyDraft } from "@/lib/draft";

export default function WritePage() {
  const router = useRouter();
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [recordDate, setRecordDate] = useState("");
  const [saving, setSaving] = useState(false);
  const [showDatePicker, setShowDatePicker] = useState(false);
  const [draftRestored, setDraftRestored] = useState(false); // 恢复草稿提示条
  const [draftKey, setDraftKey] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const pending = useRef(false);
  const draft = useDraftPersistence(
    draftKey,
    ready ? { title, content, recordDate, savedAt: 0 } : null,
  );

  useEffect(() => {
    const today = new Date().toLocaleDateString("sv-SE"); // YYYY-MM-DD 本地时区
    // 旧版全局键无法归属用户，一律清除（防跨用户泄露）
    clearLegacyDraft();
    const key = getDraftKey();
    setDraftKey(key);
    setReady(true);
    // 恢复上次未保存的草稿（仅当前用户，7 天内有效）
    const draft = loadDraft(key);
    if (draft) {
      setTitle(draft.title || "");
      setContent(draft.content);
      setRecordDate(draft.recordDate || today);
      setDraftRestored(true);
      return;
    }
    setRecordDate(today);
  }, []);

  const hasContent = Boolean(title || content);

  const handleBack = useCallback(() => {
    if (hasContent && !window.confirm("内容尚未保存，确定离开吗？")) return;
    draft.flush();
    router.back();
  }, [hasContent, router, draft]);

  // 放弃草稿：清除存储并清空编辑区（用户明确不要这段内容）
  const discardDraft = () => {
    if (!draft.discard()) return;
    setTitle("");
    setContent("");
    setRecordDate(new Date().toLocaleDateString("sv-SE"));
    setDraftRestored(false);
  };

  const handleSave = async () => {
    if (!content.trim() || pending.current) return;
    pending.current = true;
    setSaving(true);
    try {
      const record = await recordsApi.create(
        trimBlankLines(content), // 只清理首尾空白行，保留首行缩进（trim() 会误删）
        title.trim() || undefined,
        recordDate,
      );
      // 带 auto=1 标记，详情页据此判断是否自动生成思考引导（取决于设置）
      if (!draft.discard())
        showError("记录已保存，但本地草稿未清除，请下次打开时核对。");
      setDraftRestored(false);
      router.push(`/record/${record.id}?auto=1`);
    } catch (err) {
      showError("保存失败，请检查网络连接");
      pending.current = false;
      setSaving(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      handleSave();
    }
  };

  const formatDateLabel = (dateStr: string) => {
    if (!dateStr) return "今天";
    const d = new Date(dateStr);
    const today = new Date();
    if (d.toDateString() === today.toDateString()) return "今天";
    const yesterday = new Date(today);
    yesterday.setDate(yesterday.getDate() - 1);
    if (d.toDateString() === yesterday.toDateString()) return "昨天";
    return `${d.getMonth() + 1}月${d.getDate()}日`;
  };

  return (
    <AuthGuard>
      <div className="min-h-screen bg-[var(--background)]">
        <header className="sticky top-0 z-10 bg-[var(--background)]/80 backdrop-blur-sm border-b border-[var(--border)]">
          <div className="max-w-2xl mx-auto px-4 h-14 flex items-center justify-between">
            <button
              onClick={handleBack}
              className="flex items-center gap-1.5 text-[var(--muted-foreground)] hover:text-[var(--foreground)] transition-colors"
            >
              <ArrowLeft className="w-4 h-4" />
              <span className="text-sm">返回</span>
            </button>
            <div className="flex items-center gap-3">
              {/* 日期 */}
              <div className="relative">
                <button
                  onClick={() => setShowDatePicker(!showDatePicker)}
                  className="flex items-center gap-1 text-xs text-[var(--muted-foreground)] hover:text-[var(--foreground)] transition-colors"
                >
                  <Calendar className="w-3.5 h-3.5" />
                  {formatDateLabel(recordDate)}
                </button>
                {showDatePicker && (
                  <div className="absolute top-8 left-0 bg-white dark:bg-[var(--card)] rounded-xl shadow-lg border border-[var(--border)] p-2 z-20">
                    <input
                      disabled={saving}
                      type="date"
                      value={recordDate}
                      onChange={(e) => {
                        draft.resume();
                        setRecordDate(e.target.value);
                        setDraftRestored(false);
                        setShowDatePicker(false);
                      }}
                      className="text-sm border border-[var(--border)] rounded-lg px-2 py-1 outline-none focus:border-[var(--primary)]"
                    />
                  </div>
                )}
              </div>
              <span className="text-xs text-[var(--muted-foreground)]/50">
                Ctrl+Enter
              </span>
              <button
                onClick={handleSave}
                disabled={!content.trim() || saving}
                className="flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-white text-sm font-medium transition-all
                  bg-[var(--primary)] hover:opacity-90 disabled:opacity-40 disabled:cursor-not-allowed"
              >
                <Send className="w-4 h-4" />
                <span>{saving ? "保存中..." : "保存"}</span>
              </button>
            </div>
          </div>
        </header>

        <div className="max-w-2xl mx-auto px-4 pt-4">
          {draft.status && (
            <p
              role="status"
              className="text-xs text-[var(--muted-foreground)] mb-2"
            >
              {draft.status}
            </p>
          )}
          {draftRestored && (
            <div className="flex items-center justify-between gap-3 rounded-xl border border-amber-400/40 bg-amber-50/80 dark:bg-amber-500/10 px-4 py-2.5 text-sm text-amber-700 dark:text-amber-300">
              <span className="flex items-center gap-2 min-w-0">
                <span className="w-1.5 h-1.5 rounded-full bg-amber-500 inline-block shrink-0" />
                <span className="truncate">已恢复上次未保存的草稿</span>
              </span>
              <button
                onClick={discardDraft}
                className="text-xs underline underline-offset-2 shrink-0 hover:opacity-70 transition-opacity"
              >
                放弃草稿
              </button>
            </div>
          )}
        </div>

        <div className="max-w-2xl mx-auto px-4 py-8">
          {/* 标题输入 */}
          <input
            disabled={saving}
            type="text"
            value={title}
            onChange={(e) => {
              draft.resume();
              setTitle(e.target.value);
              setDraftRestored(false);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.preventDefault();
            }}
            placeholder="给这段思考一个标题（可选）"
            className="w-full bg-transparent text-2xl font-semibold text-[var(--foreground)]
              placeholder:text-[var(--muted-foreground)]/30 outline-none mb-6
              font-[family-name:var(--font-inter)]"
          />

          {/* 正文 */}
          <textarea
            disabled={saving}
            autoFocus
            value={content}
            onChange={(e) => {
              draft.resume();
              setContent(e.target.value);
              setDraftRestored(false);
            }}
            onKeyDown={(e) => {
              handleEditorKeyDown(e, content, (value) => {
                draft.resume();
                setContent(value);
              }); // Tab 缩进 / 回车自动缩进
              handleKeyDown(e); // Ctrl+Enter 保存
            }}
            placeholder="此刻，你在想什么？"
            className="w-full min-h-[50vh] bg-transparent text-[var(--foreground)] text-lg leading-relaxed
              placeholder:text-[var(--muted-foreground)]/40 resize-none outline-none
              font-[family-name:var(--font-inter)]"
          />
          {/* 字数统计 */}
          <div className="text-right text-xs text-[var(--muted-foreground)]/45 mt-2">
            共 {content.length} 字
          </div>
        </div>
      </div>
    </AuthGuard>
  );
}
