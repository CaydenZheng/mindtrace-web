// src/lib/api-client.ts
// 统一 API 客户端 — 替代 CloudBase SDK
// 自动带 JWT header、401 自动跳登录、base URL 可配置
// 默认同源（Docker 部署经 nginx 代理 /api/）；本地开发在 .env.local 设 NEXT_PUBLIC_API_BASE_URL
const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL || "";

// ============================================================
// Token 管理
// ============================================================
let _token: string | null = null;

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  if (_token) return _token;
  _token = localStorage.getItem("mindtrace_token");
  return _token;
}

export function setToken(token: string) {
  _token = token;
  if (typeof window !== "undefined") {
    localStorage.setItem("mindtrace_token", token);
  }
}

export function clearToken() {
  _token = null;
  if (typeof window !== "undefined") {
    localStorage.removeItem("mindtrace_token");
  }
}

// ============================================================
// 请求基类
// ============================================================
class ApiError extends Error {
  status: number;
  data: any;

  constructor(status: number, data: any) {
    super(`API ${status}: ${JSON.stringify(data)}`);
    this.status = status;
    this.data = data;
  }
}

async function request<T>(
  method: string,
  path: string,
  body?: any,
  options?: { rawResponse?: boolean; withTotal?: boolean },
): Promise<T> {
  const url = `${API_BASE_URL}${path}`;
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };

  // 自动带 JWT
  const token = getToken();
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  const config: RequestInit = {
    method,
    headers,
  };

  if (body && method !== "GET") {
    config.body = JSON.stringify(body);
  }

  try {
    const response = await fetch(url, config);

    // 401 → 自动跳登录
    if (
      response.status === 401 ||
      (response.status === 403 && path === "/api/auth/me")
    ) {
      clearToken();
      // 仅浏览器环境跳转
      if (
        typeof window !== "undefined" &&
        !window.location.pathname.includes("/login")
      ) {
        window.location.href = "/login";
      }
      throw new ApiError(response.status, { detail: "Unauthorized" });
    }

    // 204 No Content
    if (response.status === 204) {
      return undefined as T;
    }

    if (!response.ok) {
      const data = await response
        .json()
        .catch(() => ({ detail: "请求失败，请重试" }));
      throw new ApiError(response.status, data);
    }

    // 原始响应（非 JSON 内容，如 md/txt 导出）直接返回文本
    if (options?.rawResponse) {
      return (await response.text()) as unknown as T;
    }

    const data = await response.json();

    if (options?.withTotal) {
      // 分页：附带总数（X-Total-Count），调用方据此判断是否还有更多
      const total = Number(response.headers.get("X-Total-Count") || 0);
      return { items: data, total } as T;
    }

    return data as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    // 网络错误
    throw new ApiError(0, {
      detail: `Network error: ${(error as Error).message}`,
    });
  }
}

// ============================================================
// REST 风格导出
// ============================================================
export const api = {
  get: <T>(
    path: string,
    body?: any,
    options?: { withTotal?: boolean; rawResponse?: boolean },
  ) => request<T>("GET", path, body, options),
  post: <T>(path: string, body?: any) => request<T>("POST", path, body),
  put: <T>(path: string, body?: any) => request<T>("PUT", path, body),
  delete: <T>(path: string, body?: any) => request<T>("DELETE", path, body),
};

// ============================================================
// 类型化 API（对应后端各路由）
// ============================================================

// Auth
export const authApi = {
  register: (username: string, password: string, nickname?: string) =>
    api.post<{ access_token: string; token_type: string; user: any }>(
      "/api/auth/register",
      { username, password, nickname },
    ),

  login: (username: string, password: string) =>
    api.post<{ access_token: string; token_type: string; user: any }>(
      "/api/auth/login",
      { username, password },
    ),

  me: () => api.get<any>("/api/auth/me"),
  updateProfile: (data: { username?: string; nickname?: string }) =>
    api.put<any>("/api/auth/profile", data),
  export: (format: "json" | "md" | "txt" = "json") =>
    format === "json"
      ? api.get<any>("/api/auth/export")
      : api.get<string>(`/api/auth/export?format=${format}`, undefined, {
          rawResponse: true,
        }),
  deleteAccount: (password: string) =>
    api.delete<any>("/api/auth/account", { password }),
};

// Records (替代旧的 diaries)
function listRecords<T = any[]>(search?: string): Promise<T>;
function listRecords<T = any[]>(
  search: string | undefined,
  limit: number,
  offset: number,
): Promise<{ items: T; total: number }>;
function listRecords<T = any[]>(
  search?: string,
  limit?: number,
  offset?: number,
): Promise<any> {
  const params = new URLSearchParams();
  if (search) params.set("search", search);
  if (limit !== undefined) params.set("limit", String(limit));
  if (offset !== undefined) params.set("offset", String(offset));
  const qs = params.toString();
  if (limit !== undefined) {
    // 分页模式：返回 { items, total }
    return api.get<{ items: T; total: number }>(
      `/api/records${qs ? `?${qs}` : ""}`,
      undefined,
      { withTotal: true },
    );
  }
  return api.get<T>(`/api/records${qs ? `?${qs}` : ""}`);
}

export const recordsApi = {
  list: listRecords,
  create: (content: string, title?: string, record_date?: string) =>
    api.post<any>("/api/records", {
      content,
      title: title || "",
      record_date: record_date || "",
    }),
  get: (id: string) => api.get<any>(`/api/records/${id}`),
  neighbors: (id: string) =>
    api.get<{
      prev: { id: string; title: string; record_date: string } | null;
      next: { id: string; title: string; record_date: string } | null;
    }>(`/api/records/${id}/neighbors`),
  update: (
    id: string,
    data: {
      revision: number;
      title?: string;
      content?: string;
      record_date?: string;
    },
    clearGuidance?: boolean,
  ) =>
    api.put<any>(
      `/api/records/${id}${clearGuidance ? "?clear_guidance=true" : ""}`,
      data,
    ),
  delete: (id: string) => api.delete<void>(`/api/records/${id}`),
  onThisDay: () => api.get<any[]>("/api/records/on-this-day"),
  calendar: (month: string) =>
    api.get<Record<string, number>>(
      `/api/records/calendar?month=${encodeURIComponent(month)}`,
    ),
  byDate: (date: string) =>
    api.get<any[]>(`/api/records?record_date=${encodeURIComponent(date)}`),
};

// Think Guidance (替代旧的 thinking)
export const thinkGuidanceApi = {
  listByRecord: (recordId: string) =>
    api.get<any[]>(`/api/think-guidance/record/${recordId}`),
  get: (id: string) => api.get<any>(`/api/think-guidance/${id}`),
  answer: (guidanceId: string, questionIndex: number, answer: string) =>
    api.post<any>(`/api/think-guidance/${guidanceId}/answer`, {
      question_index: questionIndex,
      answer,
    }),
  summarize: (guidanceId: string) =>
    api.post<any>(`/api/think-guidance/${guidanceId}/summarize`, {}),
};

export interface QuestionFeedback {
  id: string;
  guidance_id: string;
  question_index: number;
  action: "accepted" | "rejected" | "regenerate";
  status: "recorded" | "pending" | "succeeded" | "failed";
  request: FeedbackInput;
  source_question: { id: string; text: string; answer?: string };
  result_guidance_id: string | null;
  result_question: { id: string; text: string } | null;
  comparison: "new" | "old" | "tie" | "both_bad" | null;
  revision: number;
  error_code: string | null;
  metrics?: {
    elapsed_ms?: number;
    usage_summary?: {
      total_tokens: number | null;
      known_total_tokens: number;
      usage_unknown_attempts: number;
    };
  };
  guidance?: any;
}

export interface FeedbackInput {
  operation_id: string;
  question_index: number;
  question_text: string;
  action: "accepted" | "rejected" | "regenerate";
  rating: "accepted" | "rejected" | null;
  reason: "unspecified" | "misunderstood" | "unclear" | "no_progress";
  comment: string;
  visible_elapsed_ms: number;
}

export const guidanceFeedbackApi = {
  listByRecord: (recordId: string) =>
    api.get<QuestionFeedback[]>(
      `/api/think-guidance/record/${recordId}/feedback`,
    ),
  submit: (guidanceId: string, body: FeedbackInput) =>
    api.post<QuestionFeedback>(
      `/api/think-guidance/${guidanceId}/feedback`,
      body,
    ),
  get: (id: string) =>
    api.get<QuestionFeedback>(`/api/think-guidance/feedback/${id}`),
  compare: (
    id: string,
    choice: NonNullable<QuestionFeedback["comparison"]>,
    revision: number,
  ) =>
    api.post<QuestionFeedback>(
      `/api/think-guidance/feedback/${id}/comparison`,
      { choice, revision },
    ),
  receipt: (id: string, elapsedMs: number) =>
    api.post<{ saved: boolean }>(`/api/think-guidance/feedback/${id}/receipt`, {
      elapsed_ms: elapsedMs,
    }),
  metrics: () => api.get<any>("/api/think-guidance/feedback/metrics"),
};

// Echo (新增)
export const echoApi = {
  listByRecord: (recordId: string) =>
    api.get<any[]>(`/api/echo/record/${recordId}`),
  get: (id: string) => api.get<any>(`/api/echo/${id}`),
  generate: (recordId: string) =>
    api.post<any>(`/api/echo/generate/${recordId}`),
};

// Preferences (替代旧的 settings)
export const preferencesApi = {
  update: (data: {
    expected: Record<string, unknown>;
    ai_tone?: string;
    auto_guidance?: boolean;
    anonymize?: boolean;
    sensitive_words?: string[];
    max_tokens?: Record<string, number>;
  }) => api.put<any>("/api/auth/preferences", data),
};

// Profile
export const profileApi = {
  get: () => api.get<any>("/api/profile"),
  update: (data: {
    trait_description?: string;
    mental_model?: any;
    reset_manual_fields?: ("trait_description" | "mental_model")[];
  }) => api.put<any>("/api/profile", data),
  refresh: () => api.post<any>("/api/profile/refresh"),
};

// AI 参数（设置页 max_tokens 调配器）
export const aiApi = {
  getParams: () => api.get<any>("/api/ai/params"),
  generateQuestions: (recordId: string) =>
    api.post<any>("/api/ai/generate-questions", { record_id: recordId }),
  analyzeAnswer: (guidanceId: string, action: "follow_up" | "summarize") =>
    api.post<any>("/api/ai/analyze-answer", {
      guidance_id: guidanceId,
      action,
    }),
};

export { ApiError };
