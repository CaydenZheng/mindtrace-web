"use client";

import { useState, useEffect, useRef } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, LogOut, Download, Trash2 } from "lucide-react";
import { AuthGuard } from "@/app/components/AuthGuard";
import { authApi, preferencesApi, aiApi, clearToken } from "@/lib/api-client";
import { showError, showInfo } from "@/lib/toast-utils";
import {
  TOKEN_KEYS,
  TOKEN_LABELS,
  TOKEN_MIN,
  TOKEN_MAX,
  TOKEN_STEP,
  diffTokens,
  type TokenKey,
} from "@/lib/ai-params";

export default function SettingsPage() {
  const router = useRouter();
  const [user, setUser] = useState<any>(null);
  const [aiTone, setAiTone] = useState("gentle");
  const [autoGuidance, setAutoGuidance] = useState(true);
  const [anonymize, setAnonymize] = useState(false);
  const [sensitiveWords, setSensitiveWords] = useState<string[]>([]);
  const [wordInput, setWordInput] = useState("");
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(true);
  const savedPreferences = useRef<Record<string, any>>({});
  const preferencePending = useRef(false);
  const [editingField, setEditingField] = useState<
    "username" | "nickname" | null
  >(null);
  const [editValue, setEditValue] = useState("");

  // AI 参数（max_tokens 调配）：默认定档 / 草稿值 / 已保存态
  const [tokenDefaults, setTokenDefaults] = useState<Record<string, number>>(
    {},
  );
  const [tokenDrafts, setTokenDrafts] = useState<Record<string, number>>({});
  const [tokensSaved, setTokensSaved] = useState<Record<string, number>>({});
  const [tokenSaving, setTokenSaving] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const [u, params] = await Promise.all([
          authApi.me(),
          aiApi.getParams().catch(() => null), // 参数端点失败不阻塞设置加载
        ]);
        setUser(u);
        const prefs = u.preferences || {};
        savedPreferences.current = prefs;
        setAiTone(prefs.ai_tone || "gentle");
        setAutoGuidance(prefs.auto_guidance === true); // Q10a：默认关闭
        setAnonymize(prefs.anonymize || false);
        setSensitiveWords(prefs.sensitive_words || []);
        if (params) {
          const defaults = params.defaults || {};
          const overrides = params.overrides || {};
          setTokenDefaults(defaults);
          // 草稿初始 = 覆盖值，缺省用默认定档（即"当前生效值"）
          const init: Record<string, number> = {};
          for (const key of TOKEN_KEYS) {
            init[key] = overrides[key] ?? defaults[key] ?? TOKEN_MIN;
          }
          setTokenDrafts(init);
          setTokensSaved({ ...init });
        }
      } catch (err) {
        console.error("加载设置失败:", err);
        showError("加载设置失败");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const applyPreferences = (prefs: Record<string, any>) => {
    savedPreferences.current = prefs;
    setAiTone(prefs.ai_tone || "gentle");
    setAutoGuidance(prefs.auto_guidance === true);
    setAnonymize(prefs.anonymize === true);
    setSensitiveWords(prefs.sensitive_words || []);
    setTokensSaved(
      Object.fromEntries(
        TOKEN_KEYS.map((key) => [
          key,
          prefs.max_tokens?.[key] ?? tokenDefaults[key] ?? TOKEN_MIN,
        ]),
      ),
    );
  };

  const savePreferences = async (changes: Record<string, any>) => {
    if (preferencePending.current || !user) return false;
    preferencePending.current = true;
    setSaving(true);
    try {
      const expected = Object.fromEntries(
        Object.keys(changes).map((key) => [
          key,
          savedPreferences.current[key] ?? null,
        ]),
      );
      const updated = await preferencesApi.update({ ...changes, expected });
      applyPreferences(updated.preferences || {});
      return true;
    } catch (err: any) {
      const conflict =
        err?.status === 409 &&
        err?.data?.detail?.code === "preferences_conflict";
      applyPreferences(
        conflict ? err.data.detail.preferences : savedPreferences.current,
      );
      showError(
        conflict
          ? "设置已在其他页面修改，已显示服务器设置；本次未保存，请核对后重试。"
          : "保存失败，已恢复已保存的设置，请重试",
      );
      return false;
    } finally {
      preferencePending.current = false;
      setSaving(false);
    }
  };

  const handleSave = (field: string, value: any) =>
    savePreferences({ [field]: value });

  const handleLogout = () => {
    clearToken();
    router.push("/login");
  };

  // AI 参数：恢复默认定档（不自动保存，需再点保存）
  const resetTokenParams = () => {
    const next: Record<string, number> = {};
    for (const key of TOKEN_KEYS) {
      next[key] = tokenDefaults[key] ?? TOKEN_MIN;
    }
    setTokenDrafts(next);
  };

  // AI 参数：保存差异项（与默认定档相同的项不入库，保持存储干净）
  const saveTokenParams = async () => {
    setTokenSaving(true);
    try {
      const diff = diffTokens(tokenDrafts, tokenDefaults);
      if (await savePreferences({ max_tokens: diff }))
        showInfo("AI 参数已保存");
    } catch (err) {
      console.error("保存 AI 参数失败:", err);
      showError("保存失败，请重试");
    } finally {
      setTokenSaving(false);
    }
  };

  const addSensitiveWord = async () => {
    const word = wordInput.trim();
    if (!word) return;
    if (sensitiveWords.includes(word)) {
      setWordInput(""); // 已存在，忽略（去重）
      return;
    }
    const next = [...sensitiveWords, word];
    if (await savePreferences({ sensitive_words: next })) setWordInput("");
  };

  const removeSensitiveWord = async (word: string) => {
    await savePreferences({
      sensitive_words: sensitiveWords.filter((w) => w !== word),
    });
  };

  const startEditProfile = (field: "username" | "nickname") => {
    setEditingField(field);
    setEditValue(
      field === "username" ? user?.username || "" : user?.nickname || "",
    );
  };

  const saveProfile = async () => {
    const value = editValue.trim();
    if (!value) {
      showError("内容不能为空");
      return;
    }
    try {
      const updated = await authApi.updateProfile(
        editingField === "username" ? { username: value } : { nickname: value },
      );
      setUser(updated);
      setEditingField(null);
    } catch (err: any) {
      showError(err?.data?.detail || "保存失败，请重试");
    }
  };

  const handleExport = async (format: "json" | "md" | "txt") => {
    try {
      const data = await authApi.export(format);
      let blob: Blob;
      let ext = format;
      if (format === "json") {
        blob = new Blob([JSON.stringify(data, null, 2)], {
          type: "application/json",
        });
      } else {
        // md/txt：后端返回纯文本（text/markdown / text/plain），直接落盘
        blob = new Blob([data as string], {
          type: format === "md" ? "text/markdown" : "text/plain",
        });
      }
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `mindtrace-export-${new Date().toISOString().slice(0, 10)}.${ext}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      console.error("导出失败:", err);
      showError("导出失败，请重试");
    }
  };

  const handleDeleteAccount = async () => {
    const confirmed = window.confirm(
      "注销账号将永久删除全部记录、回响与画像，此操作不可恢复。确定继续吗？",
    );
    if (!confirmed) return;
    const password = window.prompt("请输入密码确认注销");
    if (!password) return;
    try {
      await authApi.deleteAccount(password);
      clearToken();
      router.push("/login");
    } catch (err: any) {
      showError(err?.data?.detail || "注销失败，请重试");
    }
  };

  const toneOptions = [
    { value: "gentle", label: "温柔共情" },
    { value: "inspiring", label: "启发提问" },
    { value: "professional", label: "专业冷静" },
    { value: "concise", label: "简洁直接" },
  ];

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

  return (
    <AuthGuard>
      <div className="min-h-screen bg-[var(--background)]">
        <header className="sticky top-0 z-10 bg-[var(--background)]/80 backdrop-blur-sm border-b border-[var(--border)]">
          <div className="max-w-2xl mx-auto px-4 h-14 flex items-center justify-between">
            <button
              onClick={() => router.push("/")}
              className="flex items-center gap-1.5 text-[var(--muted-foreground)] hover:text-[var(--foreground)] transition-colors"
            >
              <ArrowLeft className="w-4 h-4" />
              <span className="text-sm">返回</span>
            </button>
            <h1 className="text-sm font-medium text-[var(--foreground)]">
              设置
            </h1>
            <div className="w-12" />
          </div>
        </header>

        <div className="max-w-2xl mx-auto px-4 py-8 space-y-6">
          <Link
            href="/evaluations"
            className="block rounded-xl border border-[var(--border)] bg-[var(--card)] p-5 text-sm font-medium hover:underline"
          >
            评测工作台
          </Link>
          {!user && <p role="alert">设置加载失败，请刷新页面后重试。</p>}
          <fieldset disabled={saving || !user} className="space-y-6">
            {saving && (
              <p
                role="status"
                className="text-xs text-[var(--muted-foreground)]"
              >
                正在保存设置...
              </p>
            )}
            {/* AI 语气 */}
            <section className="bg-white/60 dark:bg-[var(--card)]/60 rounded-xl p-5 border border-[var(--border)]">
              <h3 className="text-sm font-medium text-[var(--foreground)] mb-3">
                AI 语气风格
              </h3>
              <div className="grid grid-cols-2 gap-2">
                {toneOptions.map((opt) => (
                  <button
                    key={opt.value}
                    onClick={() => {
                      setAiTone(opt.value);
                      handleSave("ai_tone", opt.value);
                    }}
                    className={`px-4 py-3 rounded-xl text-sm border transition-all ${
                      aiTone === opt.value
                        ? "border-[var(--primary)] bg-[var(--primary)]/5 text-[var(--primary)] font-medium"
                        : "border-[var(--border)] text-[var(--muted-foreground)] hover:border-[var(--primary)]/30"
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </section>

            {/* 自动引导 */}
            <section className="bg-white/60 dark:bg-[var(--card)]/60 rounded-xl p-5 border border-[var(--border)]">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-medium text-[var(--foreground)]">
                    自动生成思考引导
                  </h3>
                  <p className="text-xs text-[var(--muted-foreground)] mt-1">
                    写完记录后自动生成 AI 反思问题
                  </p>
                </div>
                <button
                  role="switch"
                  aria-label="自动生成思考引导"
                  aria-checked={autoGuidance}
                  onClick={() => {
                    const next = !autoGuidance;
                    setAutoGuidance(next);
                    handleSave("auto_guidance", next);
                  }}
                  className={`relative w-11 h-6 rounded-full transition-colors ${
                    autoGuidance
                      ? "bg-[var(--primary)]"
                      : "bg-gray-300 dark:bg-[var(--switch-background)]"
                  }`}
                >
                  <span
                    className={`absolute top-0.5 left-0.5 w-5 h-5 bg-white dark:bg-[var(--card)] rounded-full shadow transition-transform ${
                      autoGuidance ? "translate-x-5" : ""
                    }`}
                  />
                </button>
              </div>
            </section>

            {/* 脱敏选项 */}
            <section className="bg-white/60 dark:bg-[var(--card)]/60 rounded-xl p-5 border border-[var(--border)]">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-medium text-[var(--foreground)]">
                    发送前脱敏
                  </h3>
                  <p className="text-xs text-[var(--muted-foreground)] mt-1">
                    将记录发给 AI 前替换你自定义的敏感词（替换为「已脱敏」）
                  </p>
                </div>
                <button
                  role="switch"
                  aria-label="发送前脱敏"
                  aria-checked={anonymize}
                  onClick={() => {
                    const next = !anonymize;
                    setAnonymize(next);
                    handleSave("anonymize", next);
                  }}
                  className={`relative w-11 h-6 rounded-full transition-colors ${
                    anonymize
                      ? "bg-[var(--primary)]"
                      : "bg-gray-300 dark:bg-[var(--switch-background)]"
                  }`}
                >
                  <span
                    className={`absolute top-0.5 left-0.5 w-5 h-5 bg-white dark:bg-[var(--card)] rounded-full shadow transition-transform ${
                      anonymize ? "translate-x-5" : ""
                    }`}
                  />
                </button>
              </div>
              {anonymize && (
                <div className="mt-4 space-y-3">
                  <div className="flex gap-2">
                    <input
                      value={wordInput}
                      onChange={(e) => setWordInput(e.target.value)}
                      onKeyDown={(e) => e.key === "Enter" && addSensitiveWord()}
                      placeholder="输入敏感词，回车添加"
                      className="flex-1 min-w-0 px-3 py-2 text-sm rounded-xl border border-[var(--border)] bg-[var(--input-background)] outline-none focus:border-[var(--primary)]/40"
                    />
                    <button
                      onClick={addSensitiveWord}
                      className="px-3 py-2 text-sm rounded-xl bg-[var(--primary)] text-white hover:opacity-90 shrink-0"
                    >
                      添加
                    </button>
                  </div>
                  {sensitiveWords.length === 0 ? (
                    <p className="text-xs text-[var(--muted-foreground)]">
                      未设置任何敏感词，开启后不会替换任何内容（系统不预设敏感词，请自行添加）
                    </p>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      {sensitiveWords.map((word) => (
                        <span
                          key={word}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 text-xs rounded-full border border-[var(--border)] bg-[var(--secondary)]/60 text-[var(--foreground)]"
                        >
                          {word}
                          <button
                            onClick={() => removeSensitiveWord(word)}
                            className="text-[var(--muted-foreground)] hover:text-red-500 transition-colors"
                            title="删除"
                          >
                            ×
                          </button>
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </section>

            {/* AI 参数（max_tokens 调配） */}
            {Object.keys(tokenDefaults).length > 0 && (
              <section className="bg-white/60 dark:bg-[var(--card)]/60 rounded-xl p-5 border border-[var(--border)]">
                <div className="flex items-center justify-between mb-1">
                  <h3 className="text-sm font-medium text-[var(--foreground)]">
                    AI 参数
                  </h3>
                  <button
                    onClick={resetTokenParams}
                    className="text-xs text-[var(--muted-foreground)] hover:text-[var(--primary)] transition-colors"
                  >
                    恢复默认
                  </button>
                </div>
                <p className="text-xs text-[var(--muted-foreground)] mb-4 leading-relaxed">
                  调节 AI
                  思考深度与响应时间，不改变输出篇幅（各功能有字数上限）；调低可能导致输出截断
                </p>
                <div className="space-y-3">
                  {TOKEN_KEYS.map((key: TokenKey) => {
                    const value = tokenDrafts[key] ?? TOKEN_MIN;
                    const defaultVal = tokenDefaults[key];
                    const dirty = value !== tokensSaved[key];
                    return (
                      <div key={key} className="flex items-center gap-3">
                        <span className="w-24 shrink-0 text-sm text-[var(--foreground)]">
                          {TOKEN_LABELS[key]}
                        </span>
                        <input
                          type="range"
                          min={TOKEN_MIN}
                          max={TOKEN_MAX}
                          step={TOKEN_STEP}
                          value={value}
                          onChange={(e) =>
                            setTokenDrafts((prev) => ({
                              ...prev,
                              [key]: Number(e.target.value),
                            }))
                          }
                          className="flex-1 accent-[var(--primary)]"
                        />
                        <span className="w-14 shrink-0 text-right text-xs text-[var(--foreground)] tabular-nums">
                          {value}
                        </span>
                        <span
                          className={`w-20 shrink-0 text-xs ${
                            dirty
                              ? "text-amber-600 dark:text-amber-400"
                              : "text-[var(--muted-foreground)]/60"
                          }`}
                          title="默认定档"
                        >
                          {dirty ? `默认 ${defaultVal}` : "默认"}
                        </span>
                      </div>
                    );
                  })}
                </div>
                <button
                  onClick={saveTokenParams}
                  disabled={tokenSaving}
                  className="mt-4 w-full py-2.5 rounded-xl bg-[var(--primary)] text-white text-sm hover:opacity-90 transition-all disabled:opacity-40"
                >
                  {tokenSaving ? "保存中..." : "保存 AI 参数"}
                </button>
              </section>
            )}
          </fieldset>
          {/* 账户 */}
          <section className="bg-white/60 dark:bg-[var(--card)]/60 rounded-xl p-5 border border-[var(--border)]">
            <h3 className="text-sm font-medium text-[var(--foreground)] mb-3">
              账户
            </h3>
            <div className="space-y-2 text-sm">
              {/* 用户名（可编辑） */}
              <div className="flex items-center justify-between gap-3">
                <span className="text-[var(--muted-foreground)] shrink-0">
                  用户名
                </span>
                {editingField === "username" ? (
                  <div className="flex items-center gap-2 flex-1">
                    <input
                      autoFocus
                      value={editValue}
                      onChange={(e) => setEditValue(e.target.value)}
                      onKeyDown={(e) => e.key === "Enter" && saveProfile()}
                      className="flex-1 min-w-0 px-2 py-1 text-sm rounded-lg border border-[var(--border)] bg-[var(--input-background)] outline-none focus:border-[var(--primary)]/40"
                    />
                    <button
                      onClick={saveProfile}
                      className="text-xs px-2 py-1 rounded-md bg-[var(--primary)] text-white hover:opacity-90"
                    >
                      保存
                    </button>
                    <button
                      onClick={() => setEditingField(null)}
                      className="text-xs px-2 py-1 rounded-md text-[var(--muted-foreground)] hover:bg-[var(--secondary)]"
                    >
                      取消
                    </button>
                  </div>
                ) : (
                  <div className="flex items-center gap-2">
                    <span className="text-[var(--foreground)]">
                      {user?.username || "—"}
                    </span>
                    <button
                      onClick={() => startEditProfile("username")}
                      className="text-xs text-[var(--muted-foreground)]/60 hover:text-[var(--primary)]"
                      title="修改用户名"
                    >
                      ✎
                    </button>
                  </div>
                )}
              </div>
              {/* 昵称（可编辑） */}
              <div className="flex items-center justify-between gap-3">
                <span className="text-[var(--muted-foreground)] shrink-0">
                  昵称
                </span>
                {editingField === "nickname" ? (
                  <div className="flex items-center gap-2 flex-1">
                    <input
                      autoFocus
                      value={editValue}
                      onChange={(e) => setEditValue(e.target.value)}
                      onKeyDown={(e) => e.key === "Enter" && saveProfile()}
                      className="flex-1 min-w-0 px-2 py-1 text-sm rounded-lg border border-[var(--border)] bg-[var(--input-background)] outline-none focus:border-[var(--primary)]/40"
                    />
                    <button
                      onClick={saveProfile}
                      className="text-xs px-2 py-1 rounded-md bg-[var(--primary)] text-white hover:opacity-90"
                    >
                      保存
                    </button>
                    <button
                      onClick={() => setEditingField(null)}
                      className="text-xs px-2 py-1 rounded-md text-[var(--muted-foreground)] hover:bg-[var(--secondary)]"
                    >
                      取消
                    </button>
                  </div>
                ) : (
                  <div className="flex items-center gap-2">
                    <span className="text-[var(--foreground)]">
                      {user?.nickname || "—"}
                    </span>
                    <button
                      onClick={() => startEditProfile("nickname")}
                      className="text-xs text-[var(--muted-foreground)]/60 hover:text-[var(--primary)]"
                      title="修改昵称"
                    >
                      ✎
                    </button>
                  </div>
                )}
              </div>
            </div>
            <button
              onClick={handleLogout}
              className="mt-4 w-full py-2.5 rounded-xl border border-red-200 text-red-500 text-sm
                hover:bg-red-50 transition-all flex items-center justify-center gap-2"
            >
              <LogOut className="w-4 h-4" />
              退出登录
            </button>
            <div className="mt-2 grid grid-cols-3 gap-2">
              {(
                [
                  ["json", "导出 JSON"],
                  ["md", "导出 Markdown"],
                  ["txt", "导出 TXT"],
                ] as const
              ).map(([fmt, label]) => (
                <button
                  key={fmt}
                  onClick={() => handleExport(fmt)}
                  className="py-2 rounded-xl border border-[var(--border)] text-[var(--muted-foreground)] text-xs
                    hover:border-[var(--primary)]/30 hover:text-[var(--foreground)] transition-all flex items-center justify-center gap-1.5"
                >
                  <Download className="w-3.5 h-3.5" />
                  {label}
                </button>
              ))}
            </div>
            <p className="mt-2 text-xs text-[var(--muted-foreground)]">
              Markdown/TXT
              包含正文、问答、洞察总结和回响正文；完整数据归档请选择 JSON。
            </p>
            <button
              onClick={handleDeleteAccount}
              className="mt-2 w-full py-2.5 rounded-xl border border-red-200 text-red-500 text-sm
                hover:bg-red-50 transition-all flex items-center justify-center gap-2"
            >
              <Trash2 className="w-4 h-4" />
              注销账号
            </button>
          </section>
        </div>
      </div>
    </AuthGuard>
  );
}
