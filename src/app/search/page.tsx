"use client";

import { useState, useEffect, useCallback } from "react";
import { useRouter } from "next/navigation";
import { ArrowLeft, Search as SearchIcon, X } from "lucide-react";
import { AuthGuard } from "@/app/components/AuthGuard";
import { recordsApi } from "@/lib/api-client";
import { showError } from "@/lib/toast-utils";

interface Record {
  id: string;
  content: string;
  created_at: string;
}

/** 关键词高亮：按查询词切分，命中部分 <mark> */
function Highlight({ text, query }: { text: string; query: string }) {
  const q = query.trim();
  if (!q) return <>{text}</>;
  const parts = text.split(
    new RegExp("(" + q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "gi"),
  );
  return (
    <>
      {parts.map((part, i) =>
        part.toLowerCase() === q.toLowerCase() ? (
          <mark
            key={i}
            className="bg-amber-100 text-inherit rounded-[2px] px-0.5"
          >
            {part}
          </mark>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </>
  );
}

export default function SearchPage() {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Record[]>([]);
  const [searching, setSearching] = useState(false);
  const [searched, setSearched] = useState(false);

  const doSearch = useCallback(async (q: string) => {
    if (!q.trim()) {
      setResults([]);
      setSearched(false);
      return;
    }
    setSearching(true);
    setSearched(true);
    try {
      const data = await recordsApi.list<any[]>(q.trim());
      setResults(data);
    } catch (err) {
      console.error("搜索失败:", err);
      showError("搜索失败，请重试");
    } finally {
      setSearching(false);
    }
  }, []);

  // 防抖
  useEffect(() => {
    const timer = setTimeout(() => doSearch(query), 300);
    return () => clearTimeout(timer);
  }, [query, doSearch]);

  return (
    <AuthGuard>
      <div className="min-h-screen bg-[var(--background)]">
        <header className="sticky top-0 z-10 bg-[var(--background)]/80 backdrop-blur-sm border-b border-[var(--border)]">
          <div className="max-w-2xl mx-auto px-4 h-14 flex items-center gap-3">
            <button
              onClick={() => router.push("/")}
              className="text-[var(--muted-foreground)] hover:text-[var(--foreground)] transition-colors"
            >
              <ArrowLeft className="w-4 h-4" />
            </button>
            <div className="flex-1 relative">
              <SearchIcon className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-[var(--muted-foreground)]/50" />
              <input
                autoFocus
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索你的思考记录..."
                className="w-full bg-[var(--input-background)] rounded-lg pl-9 pr-9 py-2 text-sm
                  text-[var(--foreground)] placeholder:text-[var(--muted-foreground)]/50
                  outline-none border border-transparent focus:border-[var(--primary)]/30"
              />
              {query && (
                <button
                  onClick={() => setQuery("")}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]/50 hover:text-[var(--foreground)] transition-colors"
                >
                  <X className="w-4 h-4" />
                </button>
              )}
            </div>
          </div>
        </header>

        <div className="max-w-2xl mx-auto px-4 py-6">
          {searching ? (
            <div className="text-center py-12 text-[var(--muted-foreground)] text-sm animate-pulse">
              搜索中...
            </div>
          ) : searched && results.length === 0 ? (
            <div className="text-center py-12">
              <SearchIcon className="w-10 h-10 text-[var(--muted-foreground)]/20 mx-auto mb-3" />
              <p className="text-sm text-[var(--muted-foreground)]">
                没有找到相关记录
              </p>
              <p className="text-xs text-[var(--muted-foreground)]/60 mt-1">
                换个关键词试试
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              <p className="text-xs text-[var(--muted-foreground)]/60">
                共 {results.length} 条结果
              </p>
              {results.map((r) => (
                <button
                  key={r.id}
                  onClick={() => router.push(`/record/${r.id}`)}
                  className="w-full text-left bg-white/60 dark:bg-[var(--card)]/60 rounded-xl p-4 border border-[var(--border)]
                    hover:border-[var(--primary)]/30 transition-all group"
                >
                  <p className="text-sm text-[var(--foreground)] leading-relaxed line-clamp-3">
                    <Highlight text={r.content} query={query} />
                  </p>
                  <p className="text-xs text-[var(--muted-foreground)] mt-2">
                    {new Date(r.created_at).toLocaleDateString("zh-CN")}
                  </p>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    </AuthGuard>
  );
}
