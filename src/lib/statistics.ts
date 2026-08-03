// src/lib/statistics.ts
// 统计数据计算 — 对接 FastAPI 后端
import { recordsApi, thinkGuidanceApi } from "./api-client";

const safeGetDateString = (record: any): string => {
  // 优先用日记归属日期 record_date，兜底用创建时间 created_at
  if (record.record_date) {
    try {
      const date = new Date(record.record_date);
      if (!isNaN(date.getTime())) return record.record_date.slice(0, 10);
    } catch { /* ignore */ }
  }
  if (record.created_at) {
    try {
      const date = new Date(record.created_at);
      if (!isNaN(date.getTime())) return date.toISOString().split("T")[0];
    } catch { /* ignore */ }
  }
  return new Date().toISOString().split("T")[0];
};

export interface MonthStatistics {
  totalRecords: number;
  recordDays: number;
  totalWords: number;
  progress: number;
  target: number;
  moodDistribution: Record<string, number>;
}

export interface TotalStatistics {
  checkInDays: number;
  consecutiveDays: number;
  totalRecords: number;
  totalWords: string;
}

/** 本月统计 */
export const getMonthDiaryStatistics = async (
  target: number = 30,
): Promise<MonthStatistics> => {
  try {
    const allDiaries = (await diariesApi.list()) || [];
    const allThinking = (await thinkingApi.list()) || [];

    if (allDiaries.length === 0) {
      return {
        totalRecords: 0, recordDays: 0, totalWords: 0,
        progress: 0, target, moodDistribution: {},
      };
    }

    const now = new Date();
    const currentMonth = now.getMonth();
    const currentYear = now.getFullYear();

    const monthRecords = allDiaries.filter((record) => {
      const d = new Date(safeGetDateString(record));
      return d.getMonth() === currentMonth && d.getFullYear() === currentYear;
    });

    const totalRecords = monthRecords.length;
    const recordDays = new Set(monthRecords.map((r) => safeGetDateString(r))).size;

    const recordContentWords = monthRecords.reduce(
      (sum, r) => sum + (r.content?.length || 0), 0,
    );
    const thinkingAnswerWords = allThinking.reduce(
      (sum, item) => sum + (item.answer?.length || 0), 0,
    );

    const totalWords = recordContentWords + thinkingAnswerWords;
    const progress = Math.min(Math.round((totalRecords / target) * 100), 100);
    const moodDistribution: Record<string, number> = {};

    monthRecords.forEach((record) => {
      const mood = record.mood || "neutral";
      moodDistribution[mood] = (moodDistribution[mood] || 0) + 1;
    });

    return { totalRecords, recordDays, totalWords, progress, target, moodDistribution };
  } catch (error) {
    console.error("获取本月统计数据失败：", error);
    return {
      totalRecords: 0, recordDays: 0, totalWords: 0,
      progress: 0, target: 30, moodDistribution: {},
    };
  }
};

/** 总统计 */
export const getTotalDiaryStatistics = async (): Promise<TotalStatistics> => {
  try {
    const allDiaries = (await diariesApi.list()) || [];
    const allThinking = (await thinkingApi.list()) || [];

    if (allDiaries.length === 0) {
      return { checkInDays: 0, consecutiveDays: 0, totalRecords: 0, totalWords: "0k" };
    }

    const allDates = allDiaries.map((r) => safeGetDateString(r));
    const checkInDays = new Set(allDates).size;
    const totalRecords = allDiaries.length;

    const recordWords = allDiaries.reduce((sum, r) => sum + (r.content?.length || 0), 0);
    const thinkingWords = allThinking.reduce((sum, item) => sum + (item.answer?.length || 0), 0);
    const totalWords = ((recordWords + thinkingWords) / 1000).toFixed(1) + "k";

    // 连续天数
    const dateSet = new Set(allDates);
    let consecutiveDays = 0;
    const currentDate = new Date();

    while (consecutiveDays < 365) {
      const dateStr = currentDate.toISOString().split("T")[0];
      if (dateSet.has(dateStr)) {
        consecutiveDays++;
        currentDate.setDate(currentDate.getDate() - 1);
      } else {
        break;
      }
    }

    return { checkInDays, consecutiveDays, totalRecords, totalWords };
  } catch (error) {
    console.error("获取总统计数据失败：", error);
    return { checkInDays: 0, consecutiveDays: 0, totalRecords: 0, totalWords: "0k" };
  }
};

export const formatProgressText = (total: number, target: number): string => {
  return `${total}/${target}`;
};

export const getMilestoneDays = (currentDays: number): number => {
  const milestones = [3, 7, 14, 21, 30, 50, 100, 150, 200, 300, 365];
  const nextMilestone = milestones.find((m) => m > currentDays) || milestones[milestones.length - 1];
  return nextMilestone - currentDays;
};
