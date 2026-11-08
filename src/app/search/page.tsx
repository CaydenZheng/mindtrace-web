"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { useRouter } from "next/navigation";
import { ArrowLeft, Search as SearchIcon, X } from "lucide-react";
import { AuthGuard } from "@/app/components/AuthGuard";
import { recordsApi } from "@/lib/api-client";
import { showError } from "@/lib/toast-utils";

interface Record {
  id: string;
  content: string;
  record_date: string;
  created_at: string;
}

const PAGE_SIZE = 20;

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
  const [total, setTotal] = useState(0);
  const [nextOffset, setNextOffset] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [failed, setFailed] = useState(false);
  const requestVersion = useRef(0);
  const pendingVersion = useRef<number | null>(null);

  const doSearch = useCallback(
    async (q: string, version: number, offset = 0, append = false) => {
      if (
        !q ||
        version !== requestVersion.current ||
        pendingVersion.current === version
      )
        return;
      pendingVersion.current = version;
      setSearching(true);
      setFailed(false);
      try {
        const data = await recordsApi.list<Record[]>(q, PAGE_SIZE, offset);
        if (version !== requestVersion.current) return;
        setResults((previous) =>
          append
            ? Array.from(
                new Map(
                  [...previous, ...data.items].map((record) => [
                    record.id,
                    record,
                  ]),
                ).values(),
              )
            : data.items,
        );
        setTotal(data.total);
        setNextOffset(offset + data.items.length);
        setHasMore(
          data.items.length > 0 && offset + data.items.length < data.total,
        );
        setSearched(true);
      } catch {
        if (version !== requestVersion.current) return;
        setFailed(true);
        showError("搜索失败，请重试");
      } finally {
        if (version === requestVersion.current) {
          pendingVersion.current = null;
          setSearching(false);
        }
      }
    },
    [],
  );

  const changeQuery = (value: string) => {
    // Invalidate in the input event, before the new debounce timer fires.
    requestVersion.current += 1;
    pendingVersion.current = null;
    setQuery(value);
    setResults([]);
    setTotal(0);
    setNextOffset(0);
    setHasMore(false);
    setSearching(false);
    setSearched(false);
    setFailed(false);
  };

  useEffect(() => {
    const version = ++requestVersion.current;
    const timer = setTimeout(() => void doSearch(query.trim(), version), 300);
    return () => {
      clearTimeout(timer);
      requestVersion.current += 1;
    };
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
                onChange={(e) => changeQuery(e.target.value)}
                aria-label="搜索关键词"
                placeholder="搜索你的思考记录..."
                className="w-full bg-[var(--input-background)] rounded-lg pl-9 pr-9 py-2 text-sm
                  text-[var(--foreground)] placeholder:text-[var(--muted-foreground)]/50
                  outline-none border border-transparent focus:border-[var(--primary)]/30"
              />
              {query && (
                <button
                  onClick={() => changeQuery("")}
                  aria-label="清空搜索"
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-[var(--muted-foreground)]/50 hover:text-[var(--foreground)] transition-colors"
                >
                  <X className="w-4 h-4" />
                </button>
              )}
            </div>
          </div>
        </header>

        <div className="max-w-2xl mx-auto px-4 py-6">
          {!query.trim() ? (
            <p className="text-center py-12 text-sm text-[var(--muted-foreground)]">
              输入关键词搜索记录
            </p>
          ) : searching && results.length === 0 ? (
            <div className="text-center py-12 text-[var(--muted-foreground)] text-sm animate-pulse">
              搜索中...
            </div>
          ) : failed && results.length === 0 ? (
            <div
              role="alert"
              className="text-center py-12 text-sm text-[var(--muted-foreground)]"
            >
              <p>搜索失败，尚未获取结果</p>
              <button
                className="mt-3 text-[var(--primary)]"
                onClick={() =>
                  void doSearch(query.trim(), requestVersion.current)
                }
              >
                重试搜索
              </button>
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
          ) : searched ? (
            <div className="space-y-3">
              <p className="text-xs text-[var(--muted-foreground)]/60">
                共 {total} 条结果，已显示 {results.length} 条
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
                    {r.record_date ||
                      new Date(r.created_at).toLocaleDateString("zh-CN")}
                  </p>
                </button>
              ))}
              {failed && (
                <p
                  role="alert"
                  className="text-sm text-[var(--muted-foreground)]"
                >
                  加载失败，已有结果已保留
                </p>
              )}
              {hasMore && (
                <button
                  disabled={searching}
                  onClick={() =>
                    void doSearch(
                      query.trim(),
                      requestVersion.current,
                      nextOffset,
                      true,
                    )
                  }
                  className="w-full py-3 text-sm text-[var(--primary)] disabled:opacity-50"
                >
                  {searching ? "加载中..." : failed ? "重试加载" : "加载更多"}
                </button>
              )}
            </div>
          ) : (
            <p className="text-center py-12 text-sm text-[var(--muted-foreground)]">
              等待搜索...
            </p>
          )}
        </div>
      </div>
    </AuthGuard>
  );
}
