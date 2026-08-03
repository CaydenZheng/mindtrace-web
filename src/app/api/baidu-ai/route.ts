// src/app/api/baidu-ai/route.ts
// ⚠️ DEPRECATED — AI 管线已迁移至 FastAPI 后端 (backend/routers/ai.py)
// 该文件保留作为降级通道：FastAPI 不可用时自动切回此路由
// 前端 src/lib/api/ai.ts 中 USE_FASTAPI_AI = true 时优先走 FastAPI
// 通用 AI API 代理 — 兼容 OpenAI/DeepSeek 格式
// v2: 接入 Prompt Registry + Harness 评估 + JSON 结构化输出
import { NextRequest, NextResponse } from "next/server";
import * as Sentry from "@sentry/nextjs";
import { fillTemplate } from "@/lib/ai/prompts/registry";
import {
  evaluateGenerateQuestion,
  evaluateAnalyzeAnswer,
  extractJSON,
  getFallbackQuestion,
  getFallbackAnalysis,
  getSafetyFallback,
  type EvaluationResult,
} from "@/lib/ai/harness";
import type { GenerateQuestionOutput, AnalyzeAnswerOutput } from "@/lib/ai/templates/types";

// ---- 环境变量 ----
const AI_API_KEY = process.env.AI_API_KEY;
const AI_BASE_URL = process.env.AI_BASE_URL || "https://api.deepseek.com/v1";
const AI_MODEL = process.env.AI_MODEL || "deepseek-chat";
const MAX_RETRIES = 2;

// ---- 辅助 ----
function formatRecords(records: Array<{ title?: string; category: string; content: string }>) {
  if (!records || records.length === 0) return "暂无记录";
  return records.map((r, i) => `${i + 1}. ${r.title ? `「${r.title}」` : ""}[${r.category}] ${r.content}`).join("\n");
}

/** 从日记中提取关键词 */
function extractKeywords(records: Array<{ category: string; content: string }>): string[] {
  const text = records.map((r) => r.content).join(" ");
  // 简单分词：取长度 >=2 的中文词组
  const words = text.split(/[\s，。！？、；：""''（）\n]+/).filter((w) => w.length >= 2);
  return [...new Set(words)].slice(0, 15);
}

/** 调用 OpenAI 兼容 Chat API */
async function callAI(messages: Array<{ role: string; content: string }>) {
  if (!AI_API_KEY) {
    console.error("[AI] 未配置 AI_API_KEY");
    Sentry.captureMessage("AI_API_KEY not configured", "error");
    return null;
  }

  try {
    const url = `${AI_BASE_URL}/chat/completions`;
    console.log(`[AI] → ${url} | model=${AI_MODEL} | msgs=${messages.length}`);

    const response = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${AI_API_KEY}`,
      },
      body: JSON.stringify({
        model: AI_MODEL,
        messages,
        temperature: 0.7,
        max_tokens: 1024,
      }),
    });

    const data = await response.json();

    if (data.error || !data.choices) {
      console.error("[AI] 接口报错:", JSON.stringify(data, null, 2));
      Sentry.captureMessage(`AI API error: ${JSON.stringify(data.error || data)}`, "error");
      return null;
    }
    return data.choices[0].message.content as string;
  } catch (error) {
    console.error("[AI] 调用失败:", error);
    Sentry.captureException(error, { tags: { source: "callAI" } });
    return null;
  }
}

/**
 * 带重试的 AI 调用
 * 首次失败 → 重试时添加"请严格按 JSON 格式返回"的提示
 */
async function callAIWithRetry(messages: Array<{ role: string; content: string }>) {
  for (let attempt = 0; attempt <= MAX_RETRIES; attempt++) {
    const result = await callAI(messages);
    if (result) return { result, attempts: attempt };

    if (attempt < MAX_RETRIES) {
      console.warn(`[AI] 重试 ${attempt + 1}/${MAX_RETRIES}`);
      // 重试时追加格式提示
      messages.push({
        role: "user",
        content: "请严格按照 JSON 格式返回，不要加任何额外文字。",
      });
    }
  }
  return { result: null, attempts: MAX_RETRIES };
}

// ============================================================
// POST Handler
// ============================================================
export async function POST(req: NextRequest) {
  const startTime = Date.now();

  try {
    const { type, records, question, answer } = await req.json();

    // ---- 1. 生成反思问题 ----
    if (type === "generateQuestions") {
      const recordText = formatRecords(records);
      const keywords = extractKeywords(records);

      // 使用 registry 填充模板
      const filled = fillTemplate("generate_question", {
        recordContent: recordText,
      });

      if (!filled) {
        return NextResponse.json({ success: false, data: [getFallbackQuestion().question] });
      }

      // 调用 AI
      const { result: raw, attempts } = await callAIWithRetry(filled.messages);
      const latencyMs = Date.now() - startTime;

      // 失败 → 返回兜底
      if (!raw) {
        const fb = getFallbackQuestion();
        return NextResponse.json({
          success: false,
          data: [fb.question],
          _meta: { latencyMs, attempts, fallbackUsed: true, templateVersion: filled.templateVersion },
        });
      }

      // Harness 评估
      const evalResult: EvaluationResult = evaluateGenerateQuestion(raw, keywords, []);

      // 黑名单 → 兜底
      if (evalResult.level === "black") {
        console.warn("[AI] 生成问题被 harness 判定为 black，使用兜底");
        const fb = getFallbackQuestion();
        return NextResponse.json({
          success: true,
          data: [fb.question],
          _meta: { latencyMs, attempts, evalResult, fallbackUsed: true, templateVersion: filled.templateVersion },
        });
      }

      // 解析结构化输出
      const parsed = extractJSON(raw) as GenerateQuestionOutput | null;

      const finalQuestion = parsed?.question || raw.trim();
      const displayQuestion =
        evalResult.level === "gray" ? `[AI生成] ${finalQuestion}` : finalQuestion;

      return NextResponse.json({
        success: true,
        data: [displayQuestion],
        _meta: {
          latencyMs,
          attempts,
          evalResult,
          templateVersion: filled.templateVersion,
          structured: parsed,
        },
      });
    }

    // ---- 2. 分析用户回答 ----
    if (type === "analyzeAnswer") {
      const recordText = formatRecords(records || []);

      // 使用 registry 填充模板
      const filled = fillTemplate("analyze_answer", {
        recordContent: recordText,
        question: question || "",
        answer: answer || "",
      });

      if (!filled) {
        const fb = getFallbackAnalysis();
        return NextResponse.json({
          success: false,
          data: { aiAnalysis: `${fb.summary} ${fb.perspective} ${fb.suggestion}` },
        });
      }

      // 调用 AI
      const { result: raw, attempts } = await callAIWithRetry(filled.messages);
      const latencyMs = Date.now() - startTime;

      // 失败 → 兜底
      if (!raw) {
        const fb = getFallbackAnalysis();
        return NextResponse.json({
          success: false,
          data: { aiAnalysis: `${fb.summary} ${fb.perspective} ${fb.suggestion}` },
          _meta: { latencyMs, attempts, fallbackUsed: true, templateVersion: filled.templateVersion },
        });
      }

      // Harness 评估
      const evalResult: EvaluationResult = evaluateAnalyzeAnswer(raw);

      // 黑名单 → 安全兜底
      if (evalResult.level === "black") {
        console.warn("[AI] 分析回答被 harness 判定为 black，使用安全兜底");
        const fb = evalResult.details.isSafe
          ? getFallbackAnalysis()
          : getSafetyFallback("generic");
        return NextResponse.json({
          success: true,
          data: { aiAnalysis: `${fb.summary} ${fb.perspective} ${fb.suggestion}` },
          _meta: { latencyMs, attempts, evalResult, fallbackUsed: true, templateVersion: filled.templateVersion },
        });
      }

      // 解析结构化输出
      const parsed = extractJSON(raw) as AnalyzeAnswerOutput | null;

      let aiAnalysis: string;
      if (parsed && parsed.summary && parsed.perspective && parsed.suggestion) {
        aiAnalysis = `${parsed.summary} ${parsed.perspective} ${parsed.suggestion}`;
        if (evalResult.level === "gray") {
          aiAnalysis = `[AI生成，仅供参考]\n${aiAnalysis}`;
        }
      } else {
        // 解析失败，用原始文本
        aiAnalysis = raw.trim();
      }

      return NextResponse.json({
        success: true,
        data: { aiAnalysis },
        _meta: {
          latencyMs,
          attempts,
          evalResult,
          templateVersion: filled.templateVersion,
          structured: parsed,
        },
      });
    }

    return NextResponse.json(
      { success: false, message: "无效的请求类型" },
      { status: 400 },
    );
  } catch (error) {
    console.error("[AI] POST handler 异常:", error);
    Sentry.captureException(error, { tags: { source: "POST-/api/baidu-ai" } });
    return NextResponse.json(
      { success: false, message: "服务器内部错误" },
      { status: 500 },
    );
  }
}
