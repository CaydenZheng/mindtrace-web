// src/lib/conversation-state.ts
// 对话状态机 — 驱动 AI Agent 循环的多轮对话 UI
// 对应 Stage 5.6: ConversationState → 控制 UI 展示

export type AIAction = "ask" | "analyze" | "summarize" | "done";

export interface ConversationMessage {
  role: "ai" | "user";
  content: string;
  action?: AIAction;
  timestamp: number;
}

export interface ConversationState {
  phase: "idle" | "asking" | "analyzing" | "summarizing" | "done";
  history: ConversationMessage[];
  currentQuestion: string;
  userAnswer: string;
  aiAnalysis: string;
  error: string | null;
}

const MAX_HISTORY_ROUNDS = 6;

export function createInitialState(): ConversationState {
  return {
    phase: "idle",
    history: [],
    currentQuestion: "",
    userAnswer: "",
    aiAnalysis: "",
    error: null,
  };
}

/**
 * 根据 AI 返回的 action 推进状态
 */
export function nextState(
  prev: ConversationState,
  action: AIAction,
  content: string,
): ConversationState {
  const newMsg: ConversationMessage = {
    role: action === "done" ? "ai" : "ai",
    content,
    action,
    timestamp: Date.now(),
  };

  const history = [...prev.history, newMsg].slice(-MAX_HISTORY_ROUNDS * 2);

  switch (action) {
    case "ask":
      return {
        ...prev,
        phase: "asking",
        history,
        currentQuestion: content,
        userAnswer: "",
        aiAnalysis: "",
        error: null,
      };

    case "analyze":
      return {
        ...prev,
        phase: "analyzing",
        history,
        aiAnalysis: content,
        error: null,
      };

    case "summarize":
      return {
        ...prev,
        phase: "summarizing",
        history,
        aiAnalysis: content,
        error: null,
      };

    case "done":
      return {
        ...prev,
        phase: "done",
        history,
        error: null,
      };

    default:
      return prev;
  }
}

/**
 * 用户提交回答后
 */
export function addUserAnswer(
  prev: ConversationState,
  answer: string,
): ConversationState {
  return {
    ...prev,
    phase: "analyzing",
    userAnswer: answer,
    history: [
      ...prev.history,
      {
        role: "user",
        content: answer,
        timestamp: Date.now(),
      },
    ].slice(-MAX_HISTORY_ROUNDS * 2),
  };
}

/**
 * 获取可用于记忆压缩的对话历史文本
 */
export function getConversationHistoryText(state: ConversationState): string {
  return state.history
    .map((msg) => `[${msg.role === "ai" ? "AI" : "用户"}]: ${msg.content}`)
    .join("\n");
}
