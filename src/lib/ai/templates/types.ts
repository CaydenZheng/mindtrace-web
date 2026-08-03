// src/lib/ai/templates/types.ts
// Prompt 模板系统类型定义

/** 单个 prompt 模板 */
export interface PromptTemplate {
  version: string;           // 语义化版本，如 "v1.0"
  name: string;              // 模板名，如 "generate_question"
  description: string;       // 用途说明
  system: string;            // system prompt（支持 {{变量}} 插值）
  user: string;              // user prompt（支持 {{变量}} 插值）
  variables: string[];       // 声明此模板接受的变量列表
}

/** 填充后的完整 messages（可直接发给 LLM） */
export interface FilledPrompt {
  messages: Array<{ role: "system" | "user"; content: string }>;
  templateVersion: string;
  templateName: string;
}

/** AI 生成反思问题的结构化输出 */
export interface GenerateQuestionOutput {
  question: string;
  focusTopic: string;
  depth: "surface" | "emotional" | "identity" | "existential";
  confidence: number; // 0~1
}

/** AI 分析回答的结构化输出 */
export interface AnalyzeAnswerOutput {
  summary: string;         // 情绪/想法概述
  perspective: string;     // 客观旁观视角
  suggestion: string;      // 具体行动建议
  followUpQuestion: string; // 追问（可为空字符串）
}

/** AI action 字段枚举 */
export type AIAction = "ask" | "analyze" | "summarize" | "done";

/** Agent 循环 action 响应 */
export interface AgentActionResponse {
  action: AIAction;
  content: GenerateQuestionOutput | AnalyzeAnswerOutput | string;
  reason: string;
}

/** 实验变量配置 */
export interface PromptExperiment {
  id: string;
  name: string;
  variantA: string;     // prompt 模板名
  variantB: string;     // prompt 模板名
  trafficSplit: { A: number; B: number };
  status: "running" | "completed";
  winner?: string;
  createdAt: string;
}
