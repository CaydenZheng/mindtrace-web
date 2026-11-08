// src/lib/draft.test.ts — 草稿工具单测（键隔离 / 过期 / 旧键清理）
import { describe, it, expect, beforeEach } from "vitest";
import {
  userIdFromToken,
  getDraftKey,
  DRAFT_TTL_MS,
  loadDraft,
  saveDraft,
  clearDraft,
  clearLegacyDraft,
} from "./draft";
import { setToken, clearToken } from "./api-client";

/** 生成测试用 JWT（base64url，含 - _ 字符验证解码） */
function makeToken(sub: string): string {
  const enc = (o: unknown) =>
    btoa(JSON.stringify(o))
      .replace(/\+/g, "-")
      .replace(/\//g, "_")
      .replace(/=+$/, "");
  return `${enc({ alg: "HS256" })}.${enc({ sub, exp: 9999999999 })}.sig`;
}

beforeEach(() => {
  localStorage.clear();
  clearToken();
});

describe("userIdFromToken", () => {
  it("解析 JWT payload 的 sub", () => {
    expect(userIdFromToken(makeToken("user-123"))).toBe("user-123");
  });

  it("base64url 特殊字符（- _）可正常解码", () => {
    // sub 含 base64url 字符集的字符（_ - .）
    expect(userIdFromToken(makeToken("u_ser-1.2"))).toBe("u_ser-1.2");
  });

  it("无 token / 坏 token 返回 null", () => {
    expect(userIdFromToken(null)).toBeNull();
    expect(userIdFromToken("not-a-jwt")).toBeNull();
    expect(userIdFromToken("a.b")).toBeNull();
  });
});

describe("getDraftKey", () => {
  it("按用户隔离：键含 userId", () => {
    setToken(makeToken("user-123"));
    expect(getDraftKey()).toBe("mindtrace-draft:user-123");
    clearToken();
    setToken(makeToken("user-456"));
    expect(getDraftKey()).toBe("mindtrace-draft:user-456");
  });

  it("未登录返回 null（安全默认）", () => {
    expect(getDraftKey()).toBeNull();
  });
});

describe("loadDraft / saveDraft / clearDraft", () => {
  it("写入后可读回", () => {
    const key = "mindtrace-draft:user-1";
    saveDraft(key, {
      title: "t",
      content: "正文",
      recordDate: "2026-08-05",
      savedAt: 0,
    });
    const draft = loadDraft(key);
    expect(draft?.content).toBe("正文");
    expect(draft?.savedAt).toBeGreaterThan(0); // savedAt 自动刷新为当前时间
  });

  it("只有标题的草稿也恢复", () => {
    const key = "mindtrace-draft:user-1";
    saveDraft(key, {
      title: "t",
      content: "",
      recordDate: "2026-08-05",
      savedAt: 0,
    });
    expect(loadDraft(key)?.title).toBe("t");
  });

  it("过期草稿不恢复且自动清除", () => {
    const key = "mindtrace-draft:user-1";
    // 直接构造已过期的存储数据（saveDraft 会刷新 savedAt，不适用）
    localStorage.setItem(
      key,
      JSON.stringify({
        title: "t",
        content: "很久以前的内容",
        recordDate: "2026-08-05",
        savedAt: Date.now() - DRAFT_TTL_MS - 1000,
      }),
    );
    expect(loadDraft(key)).toBeNull();
    expect(localStorage.getItem(key)).toBeNull(); // 已清除
  });

  it("clearDraft 删除", () => {
    const key = "mindtrace-draft:user-1";
    saveDraft(key, { title: "t", content: "x", recordDate: "", savedAt: 0 });
    clearDraft(key);
    expect(localStorage.getItem(key)).toBeNull();
  });
});

describe("clearLegacyDraft", () => {
  it("清理旧版全局键", () => {
    localStorage.setItem("mindtrace-draft", "旧草稿");
    clearLegacyDraft();
    expect(localStorage.getItem("mindtrace-draft")).toBeNull();
  });
});
