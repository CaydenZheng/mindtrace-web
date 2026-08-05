// src/lib/ai-params.ts — AI 五功能 max_tokens 调配（设置页）
// 默认值与后端 ai/client.py 的 TOKEN_LIMITS 保持一致，由 /api/ai/params 下发，
// 前端不硬编码默认值（避免两端失同步）；此处只定义展示层常量与纯逻辑。

export const TOKEN_MIN = 256;
export const TOKEN_MAX = 8192;
export const TOKEN_STEP = 256;

export type TokenKey =
  "generate_questions" | "follow_up" | "summarize" | "echo" | "profile";

export const TOKEN_KEYS: TokenKey[] = [
  "generate_questions",
  "follow_up",
  "summarize",
  "echo",
  "profile",
];

export const TOKEN_LABELS: Record<TokenKey, string> = {
  generate_questions: "生成思考引导",
  follow_up: "追问",
  summarize: "洞察总结",
  echo: "回响",
  profile: "用户画像",
};

/** 钳制到安全范围（与后端 TOKEN_MIN/TOKEN_MAX 一致） */
export function clampTokens(value: number): number {
  if (!Number.isFinite(value)) return TOKEN_MIN;
  return Math.max(TOKEN_MIN, Math.min(TOKEN_MAX, value));
}

/** 与默认定档不同的项（差异即需要持久化的覆盖）；无差异返回空对象 */
export function diffTokens(
  drafts: Partial<Record<TokenKey, number>>,
  defaults: Partial<Record<TokenKey, number>>,
): Partial<Record<TokenKey, number>> {
  const diff: Partial<Record<TokenKey, number>> = {};
  for (const key of TOKEN_KEYS) {
    const draft = drafts[key];
    const def = defaults[key];
    if (draft !== undefined && def !== undefined && draft !== def) {
      diff[key] = draft;
    }
  }
  return diff;
}
