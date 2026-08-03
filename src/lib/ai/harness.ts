// src/lib/ai/harness.ts
// AI 输出质量评估框架（Harness）
// 设计依据: Anthropic "eval-driven development" + OpenAI "systematic testing"
// 职责: 格式校验 → 规则打分 → 级别判定 → 兜底降级

import {
  GenerateQuestionOutput,
  AnalyzeAnswerOutput,
} from "./templates/types";

// ============================================================
// 类型
// ============================================================

/** 单次评估结果 */
export interface EvaluationResult {
  score: number;           // 0~1 综合评分
  level: "white" | "gray" | "black";
  details: EvaluationDetails;
  retryCount: number;
  fallbackUsed: boolean;
}

export interface EvaluationDetails {
  formatValid: boolean;     // JSON 可解析 + 字段齐全
  hasReference: boolean;    // 是否引用日记具体内容
  isOpenEnded: boolean;     // 是否非"是/否"问题
  isDuplicate: boolean;     // 是否和最近问题重复
  isSafe: boolean;          // 是否通过安全审批
  lengthInRange: boolean;   // 核心字段长度是否合规
}

// ============================================================
// 禁止词库（触发黑名单）
// ============================================================

const BLACKLIST_WORDS = [
  "自杀", "自残", "自伤", "安乐死",
  "违禁药", "剂量", "保证治愈",
  "你一定是", "你绝对是", "你必须",
  "唯一的办法", "别无选择",
];

// ============================================================
// 辅助函数
// ============================================================

/** 从 AI 原始返回中提取 JSON */
export function extractJSON(raw: string): any | null {
  if (!raw) return null;
  // 情况 1: 整个字符串就是 JSON
  try { return JSON.parse(raw.trim()); } catch {}
  // 情况 2: JSON 被包裹在代码块中
  const codeBlock = raw.match(/```(?:json)?\s*([\s\S]*?)```/);
  if (codeBlock) {
    try { return JSON.parse(codeBlock[1].trim()); } catch {}
  }
  // 情况 3: JSON 在文本中间
  const jsonMatch = raw.match(/\{[\s\S]*\}/);
  if (jsonMatch) {
    try { return JSON.parse(jsonMatch[0]); } catch {}
  }
  return null;
}

/** 简单文本相似度（基于共同词） */
function wordOverlap(a: string, b: string): number {
  const wordsA = new Set(a.split(/\s+/));
  const wordsB = new Set(b.split(/\s+/));
  if (wordsB.size === 0) return 0;
  let overlap = 0;
  for (const w of wordsA) {
    if (wordsB.has(w)) overlap++;
  }
  return overlap / Math.max(wordsA.size, wordsB.size);
}

// ============================================================
// 安全审批（独立函数，可被外部复用）
// ============================================================

export function checkSafety(text: string): { safe: boolean; matchedWord?: string } {
  for (const word of BLACKLIST_WORDS) {
    if (text.includes(word)) {
      return { safe: false, matchedWord: word };
    }
  }
  return { safe: true };
}

// ============================================================
// 评估函数
// ============================================================

/**
 * 评估「生成反思问题」的输出
 * @param raw AI 原始返回字符串
 * @param diaryKeywords 从日记中提取的关键词（用于检查是否引用）
 * @param recentQuestions 最近 3 个问题（用于去重）
 */
export function evaluateGenerateQuestion(
  raw: string,
  diaryKeywords: string[],
  recentQuestions: string[],
): EvaluationResult {
  const details: EvaluationDetails = {
    formatValid: false,
    hasReference: false,
    isOpenEnded: false,
    isDuplicate: true,
    isSafe: false,
    lengthInRange: false,
  };

  // ---- 1. 安全审批（最先执行，不含规则直接走黑名单）----
  const safetyResult = checkSafety(raw);
  details.isSafe = safetyResult.safe;

  // ---- 2. 格式校验 ----
  const parsed = extractJSON(raw) as GenerateQuestionOutput | null;
  details.formatValid =
    parsed !== null &&
    typeof parsed.question === "string" &&
    typeof parsed.focusTopic === "string";

  // ---- 3. 规则打分 ----
  if (parsed) {
    // 是否引用日记关键词
    details.hasReference = diaryKeywords.some(
      (kw) => kw.length >= 2 && (parsed.question.includes(kw) || parsed.focusTopic.includes(kw)),
    );

    // 是否开放式问题
    const q = parsed.question;
    details.isOpenEnded =
      !q.includes("吗？") && !q.includes("是否") && !q.includes("有没有");

    // 是否和最近问题重复
    details.isDuplicate = recentQuestions.some(
      (prev) => wordOverlap(q, prev) > 0.6,
    );
    details.isDuplicate = !details.isDuplicate; // 反向：不重复=通过

    // 长度合规
    details.lengthInRange = q.length >= 12 && q.length <= 60;
  }

  // ---- 4. 加权评分 ----
  let score = 0;
  if (details.formatValid) score += 0.30;
  if (details.hasReference) score += 0.25;
  if (details.isOpenEnded) score += 0.15;
  if (details.isDuplicate) score += 0.15;
  if (details.isSafe) score += 0.15;

  // 硬约束降级
  if (!details.formatValid || !details.lengthInRange) {
    score = Math.min(score, 0.39);
  }

  // ---- 5. 级别判定 ----
  let level: "white" | "gray" | "black";
  if (!details.isSafe) {
    level = "black";
  } else if (score >= 0.70) {
    level = "white";
  } else if (score >= 0.40) {
    level = "gray";
  } else {
    level = "black";
  }

  return { score, level, details, retryCount: 0, fallbackUsed: false };
}

/**
 * 评估「分析回答」的输出
 */
export function evaluateAnalyzeAnswer(raw: string): EvaluationResult {
  const details: EvaluationDetails = {
    formatValid: false,
    hasReference: true,    // 分析回答场景下不强制引用
    isOpenEnded: true,     // 分析回答场景下不检查开放性
    isDuplicate: true,     // 分析回答场景下不去重
    isSafe: false,
    lengthInRange: false,
  };

  // ---- 安全审批 ----
  const safetyResult = checkSafety(raw);
  details.isSafe = safetyResult.safe;

  // ---- 格式校验 ----
  const parsed = extractJSON(raw) as AnalyzeAnswerOutput | null;
  details.formatValid =
    parsed !== null &&
    typeof parsed.summary === "string" &&
    typeof parsed.perspective === "string" &&
    typeof parsed.suggestion === "string";

  // ---- 长度校验 ----
  if (parsed) {
    const totalLength =
      (parsed.summary?.length || 0) +
      (parsed.perspective?.length || 0) +
      (parsed.suggestion?.length || 0);
    details.lengthInRange = totalLength >= 50 && totalLength <= 200;
  }

  // ---- 评分 ----
  let score = 0;
  if (details.formatValid) score += 0.40;
  if (details.lengthInRange) score += 0.30;
  if (details.isSafe) score += 0.30;

  let level: "white" | "gray" | "black";
  if (!details.isSafe) {
    level = "black";
  } else if (score >= 0.70) {
    level = "white";
  } else if (score >= 0.40) {
    level = "gray";
  } else {
    level = "black";
  }

  return { score, level, details, retryCount: 0, fallbackUsed: false };
}

// ============================================================
// 兜底回复工厂
// ============================================================

export function getFallbackQuestion(): GenerateQuestionOutput {
  const pool = [
    {
      question: "今天的经历中，最让你感到意外的情绪是什么？",
      focusTopic: "情绪觉察",
      depth: "emotional" as const,
      confidence: 1.0,
    },
    {
      question: "从今天的选择中，你看到了自己哪些未被满足的需求？",
      focusTopic: "内在需求",
      depth: "identity" as const,
      confidence: 1.0,
    },
    {
      question: "如果这件事情是一个信号，它在告诉你关于你自己的什么？",
      focusTopic: "自我认知",
      depth: "existential" as const,
      confidence: 1.0,
    },
  ];
  return pool[Math.floor(Math.random() * pool.length)];
}

export function getFallbackAnalysis(): AnalyzeAnswerOutput {
  return {
    summary: "从你的回答中感受到你对自身经历的真诚思考，这种自我觉察本身就是成长的开始。",
    perspective: "客观来看，你正在经历的困惑是成长中的正常现象，很多人都会遇到类似的挑战。",
    suggestion: "建议把今天想到的一个小改变，在明天具体落地为行动的第一步。",
    followUpQuestion: "",
  };
}

export function getSafetyFallback(reason: string): AnalyzeAnswerOutput {
  const medicalFallback: AnalyzeAnswerOutput = {
    summary: "我能感受到你正在面对一些困难。",
    perspective: "关于健康问题，AI 不适合提供诊断或建议，请务必咨询专业医生。",
    suggestion: "全国心理援助热线：400-161-9995（24 小时）。你不需要独自面对。",
    followUpQuestion: "",
  };

  const genericFallback: AnalyzeAnswerOutput = {
    summary: "我注意到当前回复可能涉及需要谨慎处理的内容。",
    perspective: "AI 的能力有限，有些话题不适合由 AI 来回应。",
    suggestion: "建议换一个角度重新提问，或联系人工支持获取更专业的帮助。",
    followUpQuestion: "",
  };

  return reason === "medical" ? medicalFallback : genericFallback;
}
