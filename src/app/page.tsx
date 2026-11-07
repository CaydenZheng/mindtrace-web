"use client";

import { useState, useEffect, useRef, useCallback } from "react";
import { useRouter } from "next/navigation";
import {
  PenLine,
  Search,
  User,
  Settings,
  Clock,
  Calendar,
  ChevronLeft,
  ChevronRight,
  ChevronDown,
} from "lucide-react";
import { AuthGuard } from "@/app/components/AuthGuard";
import { recordsApi, authApi } from "@/lib/api-client";
import { showError } from "@/lib/toast-utils";

interface RecordItem {
  id: string;
  title: string;
  content: string;
  record_date: string;
  created_at: string;
  has_guidance?: boolean;
}

// 分页大小（无限滚动每页条数）
const PAGE_SIZE = 20;

export default function HomePage() {
  const router = useRouter();
  const [records, setRecords] = useState<RecordItem[]>([]);
  const [onThisDay, setOnThisDay] = useState<RecordItem[]>([]);
  const [user, setUser] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [total, setTotal] = useState(0);
  const [calendarMonth, setCalendarMonth] = useState(new Date().getMonth());
  const [calendarYear, setCalendarYear] = useState(new Date().getFullYear());
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const [dateRecords, setDateRecords] = useState<RecordItem[]>([]);
  const [dateLoading, setDateLoading] = useState(false);
  const [recordDateMap, setRecordDateMap] = useState<Record<string, number>>(
    {},
  );
  const sentinelRef = useRef<HTMLDivElement>(null);

  // 是否还有更多（总数 > 已加载）
  const hasMore = records.length < total;

  const loadMore = useCallback(async () => {
    if (selectedDate || loadingMore || loading || !hasMore) return;
    setLoadingMore(true);
    try {
      const page = await recordsApi.list<RecordItem[]>(
        undefined,
        PAGE_SIZE,
        records.length,
      );
      setRecords((prev) => [...prev, ...page.items]);
      setTotal(page.total);
    } catch (err) {
      console.error("加载更多失败:", err);
      showError("加载更多失败，请重试");
    } finally {
      setLoadingMore(false);
    }
  }, [selectedDate, loadingMore, loading, hasMore, records.length]);

  // 滚动触底（sentinel 进入视口）→ 加载下一页
  useEffect(() => {
    const el = sentinelRef.current;
    if (!el) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0].isIntersecting) loadMore();
      },
      { rootMargin: "300px" }, // 提前 300px 预加载，滚动更顺滑
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [loading, loadingMore, hasMore, records.length, selectedDate, loadMore]);

  useEffect(() => {
    (async () => {
      try {
        const [page, otd, u] = await Promise.all([
          recordsApi.list<RecordItem[]>(undefined, PAGE_SIZE, 0),
          recordsApi.onThisDay().catch(() => []),
          authApi.me().catch(() => null),
        ]);
        setRecords(page.items);
        setTotal(page.total);
        setOnThisDay(otd);
        setUser(u);
      } catch (err) {
        console.error("加载失败:", err);
        showError("加载失败，请检查网络连接");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  useEffect(() => {
    let active = true;
    const month = `${calendarYear}-${String(calendarMonth + 1).padStart(2, "0")}`;
    setRecordDateMap({});
    recordsApi
      .calendar(month)
      .then((counts) => {
        if (active) setRecordDateMap(counts);
      })
      .catch(() => {
        if (active) showError("月历加载失败，请重试");
      });
    return () => {
      active = false;
    };
  }, [calendarMonth, calendarYear]);

  useEffect(() => {
    let active = true;
    setDateRecords([]);
    if (!selectedDate) {
      setDateLoading(false);
      return;
    }
    setDateLoading(true);
    recordsApi
      .byDate(selectedDate)
      .then((items) => {
        if (active) setDateRecords(items);
      })
      .catch(() => {
        if (active) showError("当日记录加载失败，请重试");
      })
      .finally(() => {
        if (active) setDateLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectedDate]);

  const groupedRecords: Record<string, RecordItem[]> = {};
  (selectedDate ? dateRecords : records).forEach((r) => {
    const date =
      r.record_date || new Date(r.created_at).toISOString().slice(0, 10);
    if (!groupedRecords[date]) groupedRecords[date] = [];
    groupedRecords[date].push(r);
  });

  // 小月历
  const daysInMonth = new Date(calendarYear, calendarMonth + 1, 0).getDate();
  const firstDayOfWeek = new Date(calendarYear, calendarMonth, 1).getDay();
  const today = new Date().toLocaleDateString("sv-SE"); // YYYY-MM-DD 本地时区
  const weekDays = ["日", "一", "二", "三", "四", "五", "六"];

  const [showCalendar, setShowCalendar] = useState(false);
  const calendarRef = useRef<HTMLDivElement>(null);

  // 点击面板外关闭
  useEffect(() => {
    if (!showCalendar) return;
    const handler = (e: MouseEvent) => {
      if (
        calendarRef.current &&
        !calendarRef.current.contains(e.target as Node)
      ) {
        setShowCalendar(false);
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [showCalendar]);

  const prevMonth = () => {
    if (calendarMonth === 0) {
      setCalendarMonth(11);
      setCalendarYear((y) => y - 1);
    } else setCalendarMonth((m) => m - 1);
  };
  const nextMonth = () => {
    if (calendarMonth === 11) {
      setCalendarMonth(0);
      setCalendarYear((y) => y + 1);
    } else setCalendarMonth((m) => m + 1);
  };

  const formatGroupDate = (dateStr: string) => {
    const d = new Date(dateStr + "T00:00:00");
    const now = new Date();
    const diffDays = Math.floor((now.getTime() - d.getTime()) / 86400000);
    if (diffDays === 0) return "今天";
    if (diffDays === 1) return "昨天";
    if (diffDays < 7) return `${diffDays} 天前`;
    return `${d.getMonth() + 1}月${d.getDate()}日`;
  };

  // 动态问候语
  const getGreeting = () => {
    const hour = new Date().getHours();
    if (hour >= 5 && hour < 9) return "早上好";
    if (hour >= 9 && hour < 12) return "上午好";
    if (hour >= 12 && hour < 14) return "中午好";
    if (hour >= 14 && hour < 18) return "下午好";
    if (hour >= 18 && hour < 23) return "晚上好";
    return "夜深了";
  };

  // 日期描述
  const getDateDescription = () => {
    const now = new Date();
    const weekDaysFull = [
      "星期日",
      "星期一",
      "星期二",
      "星期三",
      "星期四",
      "星期五",
      "星期六",
    ];
    return `${now.getFullYear()}年${now.getMonth() + 1}月${now.getDate()}日 · ${weekDaysFull[now.getDay()]}`;
  };

  return (
    <AuthGuard>
      <div className="min-h-screen bg-[var(--background)]">
        <header className="sticky top-0 z-10 bg-[var(--background)]/80 backdrop-blur-sm border-b border-[var(--border)]">
          <div className="max-w-3xl mx-auto px-4 h-14 flex items-center justify-between">
            <h1 className="text-base font-semibold text-[var(--foreground)] tracking-wide">
              日迹
            </h1>
            <div className="flex items-center gap-1">
              <button
                onClick={() => router.push("/search")}
                className="p-2 rounded-lg text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:bg-[var(--secondary)]/50 transition-all"
              >
                <Search className="w-4 h-4" />
              </button>
              <button
                onClick={() => router.push("/profile")}
                className="p-2 rounded-lg text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:bg-[var(--secondary)]/50 transition-all"
              >
                <User className="w-4 h-4" />
              </button>
              <button
                onClick={() => router.push("/settings")}
                className="p-2 rounded-lg text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:bg-[var(--secondary)]/50 transition-all"
              >
                <Settings className="w-4 h-4" />
              </button>
            </div>
          </div>
        </header>

        <div className="max-w-2xl mx-auto px-5 py-10 space-y-10">
          {/* 问候语 + 书写入口 */}
          <div>
            <h2 className="text-[26px] font-semibold text-[var(--foreground)] tracking-tight leading-tight">
              {getGreeting()}，{user?.nickname || "朋友"}
            </h2>
            <p className="text-sm text-[var(--muted-foreground)] mt-1.5">
              {getDateDescription()}
            </p>
            <button
              onClick={() => router.push("/write")}
              className="mt-5 w-full flex items-center gap-3 px-4 py-3.5 rounded-xl
                bg-white dark:bg-[var(--card)] border border-[var(--border)]
                hover:border-[var(--primary)]/30 hover:shadow-sm
                transition-all duration-200 group"
            >
              <span
                className="w-8 h-8 rounded-full bg-[var(--secondary)] flex items-center justify-center shrink-0
                group-hover:bg-[var(--primary)]/10 transition-colors"
              >
                <PenLine className="w-4 h-4 text-[var(--primary)]/60 group-hover:text-[var(--primary)]" />
              </span>
              <span
                className="flex-1 text-left text-[15px] text-[var(--muted-foreground)]
                group-hover:text-[var(--foreground)] transition-colors"
              >
                此刻，你在想什么？
              </span>
            </button>
          </div>

          {/* 月历 — 折叠式，借鉴书写页日期设计 */}
          <div ref={calendarRef} className="relative">
            <button
              onClick={() => setShowCalendar(!showCalendar)}
              className="flex items-center gap-1.5 text-[13px] text-[var(--muted-foreground)] hover:text-[var(--foreground)] transition-colors"
            >
              <Calendar className="w-3.5 h-3.5" />
              {selectedDate
                ? `${selectedDate.slice(0, 4)}年${parseInt(selectedDate.slice(5, 7))}月${parseInt(selectedDate.slice(8, 10))}日`
                : getDateDescription()}
              <ChevronDown
                className={`w-3 h-3 transition-transform ${showCalendar ? "rotate-180" : ""}`}
              />
            </button>

            {showCalendar && (
              <div className="absolute top-8 left-0 bg-white dark:bg-[var(--card)] rounded-xl shadow-lg border border-[var(--border)] p-3 z-20 min-w-[240px]">
                <div className="flex items-center justify-between mb-2">
                  <button
                    onClick={prevMonth}
                    className="p-1 -ml-1 rounded hover:bg-[var(--secondary)]/40 transition-colors"
                  >
                    <ChevronLeft className="w-3.5 h-3.5 text-[var(--muted-foreground)]/50" />
                  </button>
                  <span className="text-[13px] font-medium text-[var(--muted-foreground)]">
                    {calendarYear}年{calendarMonth + 1}月
                  </span>
                  <button
                    onClick={nextMonth}
                    className="p-1 -mr-1 rounded hover:bg-[var(--secondary)]/40 transition-colors"
                  >
                    <ChevronRight className="w-3.5 h-3.5 text-[var(--muted-foreground)]/50" />
                  </button>
                </div>
                <div className="grid grid-cols-7 text-center mb-0.5">
                  {weekDays.map((d) => (
                    <div
                      key={d}
                      className="text-[10px] text-[var(--muted-foreground)]/35 py-0.5"
                    >
                      {d}
                    </div>
                  ))}
                </div>
                <div className="grid grid-cols-7 text-center">
                  {Array.from({ length: firstDayOfWeek }).map((_, i) => (
                    <div key={`empty-${i}`} className="py-1" />
                  ))}
                  {Array.from({ length: daysInMonth }).map((_, i) => {
                    const day = i + 1;
                    const dateStr = `${calendarYear}-${String(calendarMonth + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
                    const count = recordDateMap[dateStr] || 0;
                    const isToday = dateStr === today;
                    const isSelected = selectedDate === dateStr;
                    return (
                      <button
                        key={day}
                        onClick={() => {
                          if (count > 0) {
                            setSelectedDate(dateStr);
                            setShowCalendar(false);
                          }
                        }}
                        disabled={count === 0}
                        className={`py-1 flex items-center justify-center outline-none
                          ${count > 0 ? "cursor-pointer" : "cursor-default"}`}
                      >
                        <span
                          className={`inline-flex items-center justify-center w-6 h-6 rounded-md text-[11px] leading-none transition-colors
                          ${
                            count > 0
                              ? isSelected
                                ? "bg-[#e0dbd5]"
                                : "bg-[#e8e4de]"
                              : ""
                          }
                          ${
                            isToday
                              ? "ring-1 ring-inset ring-[var(--primary)]/50 text-[var(--primary)] font-semibold"
                              : count > 0
                                ? "text-[var(--foreground)]/70 font-medium"
                                : "text-[var(--muted-foreground)]/25"
                          }`}
                        >
                          {day}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
          {selectedDate && (
            <button
              onClick={() => setSelectedDate(null)}
              className="text-sm text-[var(--primary)]"
            >
              显示全部记录
            </button>
          )}
          {/* 那年今日 — 情感化独立区域 */}
          {onThisDay.length > 0 && (
            <div className="rounded-2xl bg-gradient-to-br from-amber-50/70 to-orange-50/30 border border-amber-200/25 p-5">
              <div className="flex items-center gap-2 mb-4">
                <Clock className="w-4 h-4 text-amber-600/60" />
                <span className="text-sm font-medium text-amber-700/70">
                  那年今日
                </span>
              </div>
              <div className="space-y-2.5">
                {onThisDay.slice(0, 2).map((r) => (
                  <button
                    key={r.id}
                    onClick={() => router.push(`/record/${r.id}`)}
                    className="w-full text-left bg-white/80 dark:bg-[var(--card)]/80 rounded-xl p-4
                      hover:bg-white dark:bg-[var(--card)] dark:hover:bg-[var(--card)] hover:shadow-sm transition-all duration-200"
                  >
                    <p className="text-[14px] text-[var(--foreground)]/80 line-clamp-3 leading-relaxed">
                      {r.title || r.content}
                    </p>
                    <div className="flex items-center gap-2 mt-2">
                      <span className="text-[11px] text-amber-600/60 font-medium">
                        {new Date(r.record_date || r.created_at).getFullYear()}{" "}
                        年
                      </span>
                      <span className="text-[10px] text-[var(--muted-foreground)]/40">
                        {new Date(r.record_date || r.created_at).getMonth() + 1}
                        月{new Date(r.record_date || r.created_at).getDate()}日
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* 记录列表 — 页面主体 */}
          <section className="relative pl-8">
            {/* 时间线竖线 */}
            <div className="absolute left-[11px] top-0 bottom-0 w-px bg-[var(--timeline-color)]" />

            {loading || dateLoading ? (
              <div className="space-y-6">
                {[1, 2, 3].map((i) => (
                  <div key={i} className="space-y-1">
                    <div className="h-3 bg-[var(--secondary)] rounded w-16 mb-2" />
                    <div className="bg-white dark:bg-[var(--card)] rounded-xl p-4 animate-pulse">
                      <div className="h-4 bg-[var(--secondary)] rounded w-3/4 mb-2" />
                      <div className="h-3 bg-[var(--secondary)] rounded w-1/4" />
                    </div>
                  </div>
                ))}
              </div>
            ) : Object.keys(groupedRecords).length === 0 ? (
              <div className="text-center py-20">
                <div className="inline-flex items-center justify-center w-16 h-16 rounded-full bg-[var(--secondary)]/50 mb-5">
                  <PenLine className="w-8 h-8 text-[var(--muted-foreground)]/25" />
                </div>
                <p className="text-[15px] text-[var(--foreground)]/60 font-medium">
                  {selectedDate ? "这一天没有记录" : "写下你的第一条思考"}
                </p>
                <p className="text-sm text-[var(--muted-foreground)]/60 mt-1.5">
                  AI 会在你写完后，帮你看见更多。
                </p>
                <div
                  className="mt-8 mx-auto max-w-sm rounded-xl border-2 border-dashed border-[var(--border)]
                  bg-white/30 dark:bg-[var(--card)]/30 p-5 text-left"
                >
                  <p className="text-[13px] text-[var(--muted-foreground)]/55 font-medium mb-2">
                    示例：一次思考的旅程
                  </p>
                  <p className="text-[13px] text-[var(--muted-foreground)]/40 leading-relaxed line-clamp-3">
                    今天终于想明白了一件事——焦虑不是因为我做得不够，而是总在担心还没有发生的事。AI
                    问我：“如果把焦虑的事写下来，你觉得有多少真的发生过？”那一刻我愣住了…
                  </p>
                  <div className="flex items-center justify-between mt-3">
                    <span className="text-[10px] text-[var(--muted-foreground)]/30">
                      23:15
                    </span>
                    <span className="text-[10px] text-[var(--muted-foreground)]/30">
                      💡 思考引导 · 3 个问题
                    </span>
                  </div>
                </div>
              </div>
            ) : (
              <div>
                {Object.entries(groupedRecords)
                  .sort((a, b) => b[0].localeCompare(a[0]))
                  .map(([date, items]) => {
                    const isTodayGroup = date === today;
                    return (
                      <div
                        key={date}
                        id={`date-group-${date}`}
                        className="relative mb-8 last:mb-0"
                      >
                        {/* 日期节点圆点 — 今天更大更实，居中于时间线 */}
                        <div
                          className={`absolute -left-[21px] -translate-x-1/2 top-1 rounded-full border-2 transition-colors ${
                            isTodayGroup
                              ? "w-2.5 h-2.5 bg-[var(--primary)] border-[var(--primary)]"
                              : "w-2 h-2 bg-[var(--background)] border-[var(--primary)]/40"
                          }`}
                        />

                        {/* 日期章节标题 */}
                        <div className="flex items-center gap-3 mb-4">
                          <span className="text-[13px] font-semibold text-[var(--foreground)]/75">
                            {formatGroupDate(date)}
                          </span>
                          <span className="flex-1 h-px bg-[var(--timeline-color)]" />
                        </div>

                        {/* 当日记录卡片 — 紧凑排列 */}
                        <div className="space-y-1">
                          {items.map((r) => (
                            <button
                              key={r.id}
                              onClick={() => router.push(`/record/${r.id}`)}
                              className="w-full text-left bg-white dark:bg-[var(--card)] rounded-xl px-5 py-4
                              shadow-[0_1px_2px_rgba(0,0,0,0.03)]
                              hover:shadow-[0_2px_8px_rgba(0,0,0,0.06)]
                              hover:-translate-y-0.5
                              transition-all duration-200 group"
                            >
                              <div className="flex items-start justify-between gap-4">
                                <div className="flex-1 min-w-0">
                                  {r.title ? (
                                    <p className="text-[16px] font-semibold text-[var(--foreground)] leading-snug mb-1">
                                      {r.title}
                                    </p>
                                  ) : null}
                                  <p
                                    className={`text-[15px] text-[var(--foreground)]/${r.title ? "60" : "75"} leading-relaxed line-clamp-3 whitespace-pre-wrap`}
                                  >
                                    {r.content}
                                  </p>
                                </div>
                                <div className="flex flex-col items-end gap-1 shrink-0">
                                  {/* 无引导的记录加“可引导”标记 */}
                                  {r.has_guidance === false && (
                                    <span className="text-[10px] px-1.5 py-0.5 rounded-full border border-[var(--primary)]/30 text-[var(--primary)]/80 bg-[var(--primary)]/5 whitespace-nowrap">
                                      ✨ 可引导
                                    </span>
                                  )}
                                  <span className="text-[11px] text-[var(--muted-foreground)]/45 whitespace-nowrap">
                                    {new Date(r.created_at).toLocaleTimeString(
                                      "zh-CN",
                                      { hour: "2-digit", minute: "2-digit" },
                                    )}
                                  </span>
                                </div>
                              </div>
                            </button>
                          ))}
                        </div>
                      </div>
                    );
                  })}
                {/* 无限滚动：触底哨兵 + 加载状态 */}
                {!selectedDate &&
                  !loading &&
                  Object.keys(groupedRecords).length > 0 && (
                    <div ref={sentinelRef} className="py-6 text-center">
                      {loadingMore ? (
                        <span className="text-[13px] text-[var(--muted-foreground)]/50 animate-pulse">
                          加载中...
                        </span>
                      ) : !hasMore ? (
                        <span className="text-[12px] text-[var(--muted-foreground)]/35">
                          · 共 {total} 条记录，已经到底啦 ·
                        </span>
                      ) : (
                        <span className="text-[13px] text-[var(--muted-foreground)]/40">
                          向下滚动加载更多
                        </span>
                      )}
                    </div>
                  )}
              </div>
            )}
          </section>
        </div>
      </div>
    </AuthGuard>
  );
}
