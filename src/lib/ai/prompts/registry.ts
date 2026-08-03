// src/lib/ai/prompts/registry.ts
// Prompt 模板注册中心 — 集中管理所有 prompt 版本的加载、变量填充和查询

import { PromptTemplate, FilledPrompt } from "../templates/types";
import { v1_generate_question } from "./v1_generate_question";
import { v1_analyze_answer } from "./v1_analyze_answer";

// ---- 注册所有模板 ----
const registry: Map<string, PromptTemplate[]> = new Map();

// 每个模板名下可以挂多个版本（按注册顺序，最后面的是最新版）
function register(template: PromptTemplate) {
  const versions = registry.get(template.name) || [];
  // 去重：同版本号不重复注册
  if (!versions.some((v) => v.version === template.version)) {
    versions.push(template);
  }
  registry.set(template.name, versions);
}

// ---- 应用启动时自动注册 ----
register(v1_generate_question);
register(v1_analyze_answer);

// ---- 公开 API ----

/**
 * 获取指定模板的最新版本
 * @param name 模板名（如 "generate_question"）
 */
export function getLatest(name: string): PromptTemplate | null {
  const versions = registry.get(name);
  if (!versions || versions.length === 0) return null;
  return versions[versions.length - 1];
}

/**
 * 获取指定模板的指定版本
 */
export function getVersion(name: string, version: string): PromptTemplate | null {
  const versions = registry.get(name);
  if (!versions) return null;
  return versions.find((v) => v.version === version) || null;
}

/**
 * 列出某模板的所有版本
 */
export function listVersions(name: string): PromptTemplate[] {
  return registry.get(name) || [];
}

/**
 * 列出所有已注册的模板名
 */
export function listAllTemplates(): string[] {
  return Array.from(registry.keys());
}

/**
 * 填充模板变量，返回可直接发给 LLM 的 messages
 * @param name 模板名
 * @param variables 变量键值对
 * @param version 可选：指定版本，不传则用最新
 */
export function fillTemplate(
  name: string,
  variables: Record<string, string>,
  version?: string,
): FilledPrompt | null {
  const template = version ? getVersion(name, version) : getLatest(name);
  if (!template) {
    console.error(`[PromptRegistry] 模板 ${name}${version ? ` v${version}` : ""} 不存在`);
    return null;
  }

  // 检查必填变量
  for (const v of template.variables) {
    if (variables[v] === undefined) {
      console.warn(`[PromptRegistry] 模板 ${name} 缺少变量: ${v}`);
    }
  }

  // 执行插值
  let system = template.system;
  let user = template.user;
  for (const [key, value] of Object.entries(variables)) {
    const placeholder = `{{${key}}}`;
    system = system.replaceAll(placeholder, value || "");
    user = user.replaceAll(placeholder, value || "");
  }

  return {
    messages: [
      { role: "system", content: system },
      { role: "user", content: user },
    ],
    templateVersion: template.version,
    templateName: template.name,
  };
}

/**
 * 动态注册一个模板（用于运行时加载实验性 prompt）
 */
export function registerTemplate(template: PromptTemplate) {
  register(template);
}
