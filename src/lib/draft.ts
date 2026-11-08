// src/lib/draft.ts — 写日记草稿（localStorage，按用户隔离 + 过期）
// 设计：
// - 键含 userId（从 JWT sub 解析）：同一浏览器不同账号互不可见
// - 7 天过期：陈旧草稿不恢复、自动清除
// - 旧版全局键 mindtrace-draft 无法归属用户，一律清除（防跨用户泄露）
import { getToken } from "./api-client";

export const DRAFT_TTL_MS = 7 * 24 * 60 * 60 * 1000; // 7 天
const LEGACY_DRAFT_KEY = "mindtrace-draft";

export interface Draft {
  title: string;
  content: string;
  recordDate: string;
  savedAt: number;
  revision?: number;
}

/** 从 JWT 解析 userId（payload.sub），失败返回 null */
export function userIdFromToken(token: string | null): string | null {
  if (!token) return null;
  try {
    const part = token.split(".")[1];
    if (!part) return null;
    // JWT 是 base64url，转标准 base64（补全长度）
    const b64 = part
      .replace(/-/g, "+")
      .replace(/_/g, "/")
      .padEnd(Math.ceil(part.length / 4) * 4, "=");
    const payload = JSON.parse(atob(b64));
    return typeof payload?.sub === "string" ? payload.sub : null;
  } catch {
    return null;
  }
}

/** 当前用户的草稿键；未登录/解析失败返回 null（安全默认：不读写） */
export function getDraftKey(recordId?: string): string | null {
  try {
    const uid = userIdFromToken(getToken());
    return uid
      ? `mindtrace-draft:${uid}${recordId ? ":record:" + recordId : ""}`
      : null;
  } catch {
    return null;
  }
}

/** 读取并校验草稿：不存在/空内容/已过期 → null（过期时自动清除） */
export function loadDraft(key: string | null): Draft | null {
  if (!key) return null;
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return null;
    const draft = JSON.parse(raw) as Draft;
    if (
      !draft ||
      typeof draft.content !== "string" ||
      typeof draft.title !== "string" ||
      typeof draft.recordDate !== "string" ||
      !Number.isFinite(draft.savedAt) ||
      (draft.revision !== undefined &&
        (!Number.isInteger(draft.revision) || draft.revision < 0))
    )
      return null;
    if (!draft.content && !draft.title && draft.revision === undefined)
      return null;
    if (Date.now() - draft.savedAt > DRAFT_TTL_MS) {
      localStorage.removeItem(key);
      return null;
    }
    return draft;
  } catch {
    return null;
  }
}

/** 写入草稿（savedAt 由调用方传入或在此刷新） */
export function saveDraft(key: string, draft: Draft): boolean {
  try {
    localStorage.setItem(
      key,
      JSON.stringify({ ...draft, savedAt: Date.now() }),
    );
    return true;
  } catch {
    return false;
  }
}

/** 清除草稿（保存成功 / 用户放弃 / 删空内容时调用） */
export function clearDraft(key: string | null): boolean {
  if (!key) return false;
  try {
    localStorage.removeItem(key);
    return true;
  } catch {
    return false;
  }
}

/** 清理旧版全局键（无用户归属，避免跨用户泄露） */
export function clearLegacyDraft(): void {
  try {
    localStorage.removeItem(LEGACY_DRAFT_KEY);
  } catch {}
}
