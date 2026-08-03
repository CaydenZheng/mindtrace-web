// src/lib/api/ai.ts
// AI API 调用 — 优先走 FastAPI，降级走 Next.js API Route
import { getToken } from "@/lib/api-client";
import { showErrorToast } from "@/lib/utils/errorHandler";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

// 是否启用 FastAPI AI（默认启用）
const USE_FASTAPI_AI = true;

/**
 * 通用 AI 请求函数
 * 优先走 FastAPI /api/ai/*，失败时降级到 Next.js /api/baidu-ai
 */
async function aiRequest(path: string, body: Record<string, any>): Promise<any> {
  if (USE_FASTAPI_AI) {
    try {
      const url = `${API_BASE_URL}/api/ai/${path}`;
      const token = getToken();
      const response = await fetch(url, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify(body),
      });
      const data = await response.json();
      if (data.success === false || !response.ok) {
        throw new Error(data.message || "AI 请求失败");
      }
      return data;
    } catch (error) {
      console.warn("[AI] FastAPI 调用失败，降级到 Next.js API Route:", error);
      // Fall through to Next.js route
    }
  }

  // 降级：Next.js API Route
  const response = await fetch("/api/baidu-ai", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return response.json();
}

/**
 * AI 基于用户记录生成启发性提问
 */
export const generateQuestionsByAi = async (records: any[]): Promise<string[]> => {
  try {
    const data = await aiRequest("generate", { records });

    if (!data.success) {
      showErrorToast("AI生成思考问题失败，已使用默认问题");
      return ["今天的经历中，你觉得最让自己意外的情绪卡点是什么？", "从今天的选择中，你看到了自己哪些未被满足的需求？"];
    }

    return data.data;
  } catch (error) {
    showErrorToast(`AI调用失败：${(error as Error).message}，已使用默认问题`);
    return ["今天的记录中，你最想深入探索的困惑点是什么？", "如果重来一次，你会做出哪些不同的行为选择？"];
  }
};

/**
 * AI 生成日终总结
 */
export const summarizeDayByAi = async (records: any[]): Promise<string> => {
  try {
    const data = await aiRequest("summarize", { records });
    if (!data.success || !data.data?.summary) return "";
    return data.data.summary;
  } catch (error) {
    console.error("[AI] summarizer 失败:", error);
    return "";
  }
};

/**
 * AI 分析用户回答
 */
export const analyzeAnswerByAi = async (
  question: string,
  answer: string,
  records: any[] = [],
): Promise<{ aiAnalysis: string; _meta?: any }> => {
  try {
    const data = await aiRequest("analyze", { question, answer, records });

    if (!data.success) {
      showErrorToast("AI分析回答失败，已使用默认分析");
      return {
        aiAnalysis:
          "从你的回答中能感受到真实的情绪和思考，这种自我觉察本身就是成长的开始。客观来看，你的选择反映了当下最真实的需求，无需苛责自己。建议接下来可以试着把这种思考转化为具体行动，哪怕只是一个小改变，也是向前的一步。",
      };
    }

    return { aiAnalysis: data.data.aiAnalysis, _meta: data._meta };
  } catch (error) {
    showErrorToast(`AI分析失败：${(error as Error).message}，已使用默认分析`);
    return {
      aiAnalysis:
        "你的回答展现了对自身经历的深度思考，这种真诚的自我对话非常珍贵。客观而言，你面对的困惑是成长过程中的正常现象，无需焦虑。建议给自己一些时间沉淀，同时尝试从小事入手，把思考转化为可落地的行动。",
      _meta: null,
    };
  }
};
