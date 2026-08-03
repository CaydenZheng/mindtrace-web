// src/app/types/ai.ts
// AI 交互相关类型定义

/** AI 请求类型 */
export type AIRequestType = 'generateQuestions' | 'analyzeAnswer';

/** 生成问题请求参数 */
export interface GenerateQuestionsRequest {
  type: 'generateQuestions';
  records: Array<{
    category: string;
    content: string;
  }>;
}

/** 分析回答请求参数 */
export interface AnalyzeAnswerRequest {
  type: 'analyzeAnswer';
  question: string;
  answer: string;
}

/** AI 请求联合类型 */
export type AIRequest = GenerateQuestionsRequest | AnalyzeAnswerRequest;

/** 生成问题响应 */
export interface GenerateQuestionsResponse {
  success: boolean;
  data: string[];
  message?: string;
}

/** 分析回答响应 */
export interface AnalyzeAnswerResponse {
  success: boolean;
  data: {
    aiAnalysis: string;
  };
  message?: string;
}
