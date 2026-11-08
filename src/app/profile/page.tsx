"use client";

import { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import {
  ArrowLeft,
  Brain,
  Edit3,
  Save,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import { AuthGuard } from "@/app/components/AuthGuard";
import { authApi, profileApi } from "@/lib/api-client";
import { showError } from "@/lib/toast-utils";

export default function ProfilePage() {
  const router = useRouter();
  const [user, setUser] = useState<any>(null);
  const [profile, setProfile] = useState<any>({
    trait_description: "",
    mental_model: null,
    record_count: 0,
  });
  const [editing, setEditing] = useState(false);
  const [editText, setEditText] = useState("");
  const [saving, setSaving] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const [u, p] = await Promise.all([authApi.me(), profileApi.get()]);
        setUser(u);
        setProfile(p);
        setEditText(p.trait_description || "");
      } catch (err) {
        console.error("加载画像失败:", err);
        showError("加载画像失败");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const handleSave = async () => {
    setSaving(true);
    try {
      const updated = await profileApi.update({ trait_description: editText });
      setProfile(updated);
      setEditing(false);
    } catch (err) {
      console.error("保存失败:", err);
      showError("保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      const updated = await profileApi.refresh();
      setProfile(updated);
      setEditText(updated.trait_description || "");
    } catch (err: any) {
      console.error("刷新失败:", err);
      showError(err?.data?.detail || "刷新失败，请确保有至少 3 条记录");
    } finally {
      setRefreshing(false);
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

  const hasProfile = profile.trait_description || profile.mental_model;
  const mental = profile.mental_model || {};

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
              我的画像
            </h1>
            <div className="w-12" />
          </div>
        </header>

        <div className="max-w-2xl mx-auto px-4 py-8 space-y-8">
          <p className="text-xs text-[var(--muted-foreground)] mt-2">
            基于近期记录的暂时观察，可以纠正，不是人格定论。
          </p>
          <p className="text-xs text-[var(--muted-foreground)]">
            手动修改的部分会保留，AI
            刷新不会覆盖；修改正文或日期、删除记录后，AI
            推导部分会清除，需重新生成。
          </p>
          {hasProfile && !profile.manual_fields?.length && (
            <p className="text-xs text-[var(--muted-foreground)]">
              旧画像没有手动修改标记；需要保留的描述请先编辑保存，再修改或删除相关记录。
            </p>
          )}
          {profile.needs_refresh && (
            <p role="status" className="text-sm text-[var(--muted-foreground)]">
              记录或画像规则已变化，AI 部分等待重新生成。
            </p>
          )}
          {profile.manual_fields?.includes("trait_description") && (
            <div className="text-xs text-[var(--muted-foreground)]">
              特质描述已手动保留。
              <button
                disabled={saving || refreshing || editing}
                className="ml-2 underline"
                onClick={async () => {
                  if (
                    !window.confirm(
                      "解除保留会清空当前特质描述，之后可由 AI 重新生成。确定继续吗？",
                    )
                  )
                    return;
                  setSaving(true);
                  try {
                    const updated = await profileApi.update({
                      reset_manual_fields: ["trait_description"],
                    });
                    setProfile(updated);
                    setEditText(updated.trait_description || "");
                  } catch {
                    showError("解除保留失败，原内容未改变");
                  } finally {
                    setSaving(false);
                  }
                }}
              >
                解除手动保留
              </button>
            </div>
          )}
          {/* 刷新按钮 */}
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Brain className="w-5 h-5 text-[var(--primary)]" />
              <h2 className="text-base font-semibold text-[var(--foreground)]">
                AI 对你的理解
              </h2>
            </div>
            <button
              onClick={handleRefresh}
              disabled={
                refreshing || saving || editing || profile.record_count < 3
              }
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium
                border border-[var(--primary)]/30 text-[var(--primary)] hover:bg-[var(--primary)]/5
                transition-all disabled:opacity-40 disabled:cursor-not-allowed"
              title={
                profile.record_count < 3
                  ? `需要至少 3 条记录（当前 ${profile.record_count} 条）`
                  : "AI 重新分析"
              }
            >
              <RefreshCw
                className={`w-3.5 h-3.5 ${refreshing ? "animate-spin" : ""}`}
              />
              {refreshing ? "分析中..." : "刷新画像"}
            </button>
          </div>

          {/* 特质描述 */}
          <section className="bg-white/60 dark:bg-[var(--card)]/60 rounded-xl p-6 border border-[var(--border)] space-y-4">
            {hasProfile ? (
              <>
                <div className="space-y-1">
                  <p className="text-xs text-[var(--muted-foreground)]">
                    特质描述
                  </p>
                  {editing ? (
                    <div className="space-y-3">
                      <textarea
                        value={editText}
                        onChange={(e) => setEditText(e.target.value)}
                        className="w-full bg-[var(--input-background)] rounded-lg p-3 text-sm text-[var(--foreground)] resize-none outline-none border border-[var(--border)] focus:border-[var(--primary)]/30 min-h-[100px]"
                      />
                      <div className="flex gap-2">
                        <button
                          onClick={handleSave}
                          disabled={saving}
                          className="flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-medium bg-[var(--primary)] text-white hover:opacity-90 transition-all"
                        >
                          <Save className="w-3.5 h-3.5" />
                          {saving ? "保存中..." : "保存"}
                        </button>
                        <button
                          onClick={() => setEditing(false)}
                          className="px-4 py-1.5 rounded-lg text-xs text-[var(--muted-foreground)] hover:text-[var(--foreground)] transition-colors"
                        >
                          取消
                        </button>
                      </div>
                    </div>
                  ) : (
                    <>
                      <p className="text-sm text-[var(--foreground)] leading-relaxed">
                        {profile.trait_description}
                      </p>
                      <button
                        disabled={refreshing || saving}
                        onClick={() => {
                          setEditText(profile.trait_description || "");
                          setEditing(true);
                        }}
                        className="flex items-center gap-1.5 text-xs text-[var(--muted-foreground)] hover:text-[var(--primary)] transition-colors mt-2"
                      >
                        <Edit3 className="w-3.5 h-3.5" />
                        编辑
                      </button>
                    </>
                  )}
                </div>
              </>
            ) : (
              <div className="text-center py-8">
                <Brain className="w-10 h-10 text-[var(--muted-foreground)]/20 mx-auto mb-3" />
                <p className="text-sm text-[var(--muted-foreground)]">
                  多写几篇思考记录后，AI 会慢慢了解你
                </p>
                <p className="text-xs text-[var(--muted-foreground)]/60 mt-1">
                  至少需要 3 条记录才能生成画像（当前 {profile.record_count}{" "}
                  条）
                </p>
              </div>
            )}
          </section>

          {/* 思维模型 */}
          {hasProfile && (
            <section className="space-y-4">
              <h3 className="text-sm font-semibold text-[var(--foreground)] flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-[var(--primary)]" />
                思维模型
              </h3>
              <div className="grid grid-cols-1 gap-3">
                {mental.core_themes?.length > 0 && (
                  <div className="bg-white/60 dark:bg-[var(--card)]/60 rounded-xl p-4 border border-[var(--border)]">
                    <p className="text-xs text-[var(--muted-foreground)] mb-2">
                      核心主题
                    </p>
                    <div className="flex flex-wrap gap-2">
                      {mental.core_themes.map((t: string, i: number) => (
                        <span
                          key={i}
                          className="px-2.5 py-1 rounded-full bg-[var(--secondary)]/50 text-xs text-[var(--foreground)]"
                        >
                          {t}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
                {mental.typical_patterns?.length > 0 && (
                  <div className="bg-white/60 dark:bg-[var(--card)]/60 rounded-xl p-4 border border-[var(--border)]">
                    <p className="text-xs text-[var(--muted-foreground)] mb-2">
                      近期观察到的模式
                    </p>
                    <ul className="space-y-1.5">
                      {mental.typical_patterns.map((p: string, i: number) => (
                        <li
                          key={i}
                          className="text-xs text-[var(--foreground)] flex items-start gap-2"
                        >
                          <span className="text-[var(--primary)] mt-0.5">
                            •
                          </span>
                          {p}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {mental.growth_edges?.length > 0 && (
                  <div className="bg-white/60 dark:bg-[var(--card)]/60 rounded-xl p-4 border border-[var(--border)]">
                    <p className="text-xs text-[var(--muted-foreground)] mb-2">
                      成长方向
                    </p>
                    <ul className="space-y-1.5">
                      {mental.growth_edges.map((g: string, i: number) => (
                        <li
                          key={i}
                          className="text-xs text-[var(--foreground)] flex items-start gap-2"
                        >
                          <span className="text-green-500 mt-0.5">↑</span>
                          {g}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            </section>
          )}

          {/* 偏好摘要 */}
          <section className="bg-white/60 dark:bg-[var(--card)]/60 rounded-xl p-4 border border-[var(--border)] space-y-3">
            <h3 className="text-sm font-medium text-[var(--foreground)]">
              偏好设置
            </h3>
            <div className="grid grid-cols-2 gap-3">
              <div className="text-xs text-[var(--muted-foreground)]">
                <span className="block">AI 语气</span>
                <span className="font-medium text-[var(--foreground)]">
                  {user?.preferences?.ai_tone === "gentle"
                    ? "温柔共情"
                    : user?.preferences?.ai_tone === "inspiring"
                      ? "启发提问"
                      : user?.preferences?.ai_tone === "professional"
                        ? "专业冷静"
                        : user?.preferences?.ai_tone === "concise"
                          ? "简洁直接"
                          : "温柔共情"}
                </span>
              </div>
              <div className="text-xs text-[var(--muted-foreground)]">
                <span className="block">记录数</span>
                <span className="font-medium text-[var(--foreground)]">
                  {profile.record_count} 条
                </span>
              </div>
            </div>
            <button
              onClick={() => router.push("/settings")}
              className="text-xs text-[var(--primary)] hover:underline"
            >
              前往设置 →
            </button>
          </section>
        </div>
      </div>
    </AuthGuard>
  );
}
