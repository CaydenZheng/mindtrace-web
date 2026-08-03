// src/app/types/record.ts
// 日记记录相关类型定义

/** 日记记录基础字段 */
export interface DiaryRecord {
  id: string;
  title: string;
  category: string;
  content: string;
  timestamp: string;
  date?: string;
  createTime?: string;
  updateTime?: string;
  mood?: 'happy' | 'neutral' | 'sad' | 'anxious' | 'grateful';
}

/** 创建记录的输入类型（不含 id） */
export type CreateDiaryRecord = Omit<DiaryRecord, 'id'>;

/** 历史记录（与 DiaryRecord 结构一致，用于历史视图） */
export type HistoryRecord = DiaryRecord;

/** 思考引导记录 */
export interface ThinkingRecord {
  id: string;
  _id?: string;
  question: string;
  answer?: string;
  aiAnalysis?: string;
  timestamp: string;
  createDate: string;
  createTime?: string;
  isAnswered: boolean;
  _openid?: string;
}

/** 每日总结 */
export interface DailySummary {
  id: string;
  content: string;
  date: string;
  updateTime: string;
}
