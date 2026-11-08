// src/lib/api-client.test.ts — 统一 API 客户端单测（地基防御）
// 覆盖：Token 管理 / Authorization 注入 / 401 清 token 跳登录 / 204 / 错误处理 / 网络错误
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";
import {
  api,
  authApi,
  getToken,
  setToken,
  clearToken,
  ApiError,
  recordsApi,
  aiApi,
  preferencesApi,
} from "./api-client";

// ---- 工具 ----

/** 替换 window.location 为可控对象（避免 jsdom 真实导航） */
function mockLocation(pathname: string) {
  const loc = { pathname, href: "" } as unknown as Location;
  Object.defineProperty(window, "location", {
    value: loc,
    writable: true,
    configurable: true,
  });
  return loc;
}

function mockResponse(status: number, data?: unknown, ok?: boolean) {
  return {
    status,
    ok: ok ?? (status >= 200 && status < 300),
    json: async () => data,
  } as Response;
}

const fetchMock = vi.fn();

beforeEach(() => {
  localStorage.clear();
  clearToken();
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

// ---- Token 管理 ----

describe("Token 管理", () => {
  it("setToken 写入 localStorage 与内存缓存", () => {
    setToken("jwt-token");
    expect(localStorage.getItem("mindtrace_token")).toBe("jwt-token");
    expect(getToken()).toBe("jwt-token");
  });

  it("clearToken 清除 localStorage 与内存缓存", () => {
    setToken("jwt-token");
    clearToken();
    expect(localStorage.getItem("mindtrace_token")).toBeNull();
    expect(getToken()).toBeNull();
  });
});

// ---- 请求基类 ----

describe("request 请求基类", () => {
  it("编辑和设置请求携带读取版本及字段原值", async () => {
    fetchMock.mockResolvedValue(mockResponse(200, {}));
    await recordsApi.update("r1", { revision: 7, content: "人工编辑" });
    await preferencesApi.update({
      anonymize: true,
      expected: { anonymize: false },
    });
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
      revision: 7,
      content: "人工编辑",
    });
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({
      anonymize: true,
      expected: { anonymize: false },
    });
  });
  it("导出失败抛出错误，不能把错误页当作备份内容", async () => {
    fetchMock.mockResolvedValue(mockResponse(500, { detail: "导出失败" }));
    await expect(authApi.export("md")).rejects.toMatchObject({
      status: 500,
      data: { detail: "导出失败" },
    });
  });

  it("业务权限 403 保留登录状态和原始错误", async () => {
    setToken("valid-token");
    const loc = mockLocation("/settings");
    fetchMock.mockResolvedValue(mockResponse(403, { detail: "没有操作权限" }));
    await expect(api.post("/api/ai/hooks/toggle", {})).rejects.toMatchObject({
      status: 403,
      data: { detail: "没有操作权限" },
    });
    expect(getToken()).toBe("valid-token");
    expect(loc.href).toBe("");
  });

  it("AI 请求使用同源地址并携带登录凭证", async () => {
    setToken("valid-token");
    fetchMock.mockResolvedValue(mockResponse(200, {}));
    await aiApi.generateQuestions("record-1");
    await aiApi.analyzeAnswer("guidance-1", "follow_up");
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "/api/ai/generate-questions",
      "/api/ai/analyze-answer",
    ]);
    expect(fetchMock.mock.calls[1][1].headers.Authorization).toBe(
      "Bearer valid-token",
    );
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({
      guidance_id: "guidance-1",
      action: "follow_up",
    });
  });

  it("携带 token 时注入 Authorization header，且 URL 为相对路径（同源部署）", async () => {
    setToken("jwt-123");
    fetchMock.mockResolvedValue(mockResponse(200, { ok: true }));

    await api.get("/api/records");

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/records");
    const headers = init.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer jwt-123");
  });

  it("无 token 时不带 Authorization header", async () => {
    fetchMock.mockResolvedValue(mockResponse(200, { ok: true }));

    await api.get("/api/records");

    const [, init] = fetchMock.mock.calls[0];
    const headers = init.headers as Record<string, string>;
    expect(headers.Authorization).toBeUndefined();
  });

  it("POST 序列化 body 并设置 Content-Type", async () => {
    fetchMock.mockResolvedValue(mockResponse(201, { id: "1" }));

    await api.post("/api/records", { content: "hello" });

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/records");
    expect(init.method).toBe("POST");
    expect(init.body).toBe(JSON.stringify({ content: "hello" }));
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe(
      "application/json",
    );
  });

  it("401 时清除 token 并跳转 /login", async () => {
    setToken("expired");
    const loc = mockLocation("/record/abc");
    fetchMock.mockResolvedValue(mockResponse(401, { detail: "Unauthorized" }));

    await expect(api.get("/api/auth/me")).rejects.toThrow(ApiError);
    expect(localStorage.getItem("mindtrace_token")).toBeNull();
    expect(loc.href).toBe("/login");
  });

  it("已在 /login 页收到 401 时不重复跳转（但同样清 token）", async () => {
    setToken("expired");
    const loc = mockLocation("/login");
    fetchMock.mockResolvedValue(mockResponse(401, { detail: "Unauthorized" }));

    await expect(api.get("/api/auth/me")).rejects.toThrow(ApiError);
    expect(localStorage.getItem("mindtrace_token")).toBeNull();
    expect(loc.href).toBe("");
  });

  it("403 同样清除 token", async () => {
    setToken("forbidden");
    mockLocation("/record/abc");
    fetchMock.mockResolvedValue(mockResponse(403, { detail: "Forbidden" }));

    await expect(api.get("/api/auth/me")).rejects.toThrow(ApiError);
    expect(localStorage.getItem("mindtrace_token")).toBeNull();
  });

  it("204 返回 undefined（不解析 body）", async () => {
    fetchMock.mockResolvedValue(mockResponse(204, undefined));

    const result = await api.delete("/api/records/1");
    expect(result).toBeUndefined();
  });

  it("非 2xx 抛 ApiError 并携带响应数据", async () => {
    fetchMock.mockResolvedValue(
      mockResponse(409, { detail: "用户名已被注册" }),
    );

    await expect(authApi.register("alice", "pass1234")).rejects.toMatchObject({
      status: 409,
      data: { detail: "用户名已被注册" },
    });
  });

  it("网络错误包装为 ApiError(0) 并带 Network error 信息", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));

    const err = await api.get("/api/records").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(0);
    expect(err.data.detail).toContain("Network error");
  });

  it("API 对象方法拼接正确路径", async () => {
    fetchMock.mockResolvedValue(mockResponse(200, []));
    await api.get("/api/records");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/records");

    fetchMock.mockResolvedValue(mockResponse(200, {}));
    await api.delete("/api/records/abc");
    expect(fetchMock.mock.calls[1][0]).toBe("/api/records/abc");
    expect(fetchMock.mock.calls[1][1].method).toBe("DELETE");
  });

  it("withTotal 时解析 X-Total-Count 返回 { items, total }", async () => {
    fetchMock.mockResolvedValue({
      status: 200,
      ok: true,
      headers: new Headers({ "X-Total-Count": "137" }),
      json: async () => [{ id: "1" }],
    } as Response);

    const page = await recordsApi.list(undefined, 20, 40);
    expect(page.items).toHaveLength(1);
    expect(page.total).toBe(137);

    const url = fetchMock.mock.calls[0][0] as string;
    expect(url).toContain("limit=20");
    expect(url).toContain("offset=40");
  });

  it("无 limit 时保持数组返回（旧行为）", async () => {
    fetchMock.mockResolvedValue(mockResponse(200, [{ id: "1" }, { id: "2" }]));

    const all = await recordsApi.list();
    expect(Array.isArray(all)).toBe(true);
    expect(all).toHaveLength(2);
    expect((fetchMock.mock.calls[0][0] as string).includes("limit")).toBe(
      false,
    );
  });
});
