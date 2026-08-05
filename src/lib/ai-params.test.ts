// src/lib/ai-params.test.ts — max_tokens 调配纯逻辑单测
import { describe, it, expect } from "vitest";
import {
  TOKEN_MIN,
  TOKEN_MAX,
  TOKEN_KEYS,
  clampTokens,
  diffTokens,
} from "./ai-params";

describe("clampTokens", () => {
  it("范围内原样返回", () => {
    expect(clampTokens(2048)).toBe(2048);
  });

  it("低于下限钳制", () => {
    expect(clampTokens(1)).toBe(TOKEN_MIN);
    expect(clampTokens(-100)).toBe(TOKEN_MIN);
  });

  it("高于上限钳制", () => {
    expect(clampTokens(99999)).toBe(TOKEN_MAX);
  });

  it("非法值回落下限", () => {
    expect(clampTokens(NaN)).toBe(TOKEN_MIN);
  });
});

describe("diffTokens", () => {
  const defaults = {
    generate_questions: 2048,
    follow_up: 512,
    summarize: 3072,
    echo: 3072,
    profile: 3072,
  };

  it("无差异返回空对象", () => {
    expect(diffTokens({ ...defaults }, defaults)).toEqual({});
  });

  it("只返回有差异的项", () => {
    const drafts = { ...defaults, generate_questions: 4096, echo: 5120 };
    expect(diffTokens(drafts, defaults)).toEqual({
      generate_questions: 4096,
      echo: 5120,
    });
  });

  it("缺失项不参与差异", () => {
    expect(diffTokens({}, defaults)).toEqual({});
  });

  it("覆盖全部 key", () => {
    expect(TOKEN_KEYS).toHaveLength(5);
  });
});
