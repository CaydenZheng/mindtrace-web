// src/lib/text-editor.ts — 文本编辑增强工具（文字应用基础体验）
// Tab 缩进 / Shift+Tab 反缩进 / 回车自动继承缩进
// 纯函数设计：输入 (value, 光标起止) → 输出 (新 value, 新光标起止)，便于单测与接入 textarea

export interface EditResult {
  value: string;
  start: number;
  end: number;
}

export const INDENT = "  "; // 2 空格缩进

/**
 * 保存前清理：去掉首尾的空白行，但保留首行行首缩进。
 * 注意：不能用 content.trim()——它会连首行缩进一起删掉（历史 bug：
 * 日记第一次保存时首行缩进丢失）。这里只清理"整行为空白"的行。
 */
export function trimBlankLines(value: string): string {
  return value
    .replace(/^(?:[ \t]*\r?\n)+/, "") // 开头：连续空白行整行移除
    .replace(/(?:\r?\n[ \t]*)+$/, ""); // 结尾：连续空白行整行移除
}

function lineStartOf(value: string, pos: number): number {
  return value.lastIndexOf("\n", pos - 1) + 1;
}

/**
 * Tab：
 * - 无选中：光标处插入缩进
 * - 有选中：选中区域每行行首加缩进（整体缩进）
 *   （选区以换行结尾时，结尾行不参与，避免留下空缩进行）
 */
export function applyTab(
  value: string,
  start: number,
  end: number,
): EditResult {
  // 无选中：光标处插入缩进
  if (start === end) {
    return {
      value: value.slice(0, start) + INDENT + value.slice(end),
      start: start + INDENT.length,
      end: end + INDENT.length,
    };
  }

  const regionStart = lineStartOf(value, start);
  const regionEnd = lineStartOf(value, end);
  const includeLastLine = value[end - 1] !== "\n";

  let newValue = value.slice(0, regionStart);
  let lines = 0;
  let p = regionStart;
  for (;;) {
    if (p === regionEnd && !includeLastLine) {
      newValue += value.slice(p);
      break;
    }
    newValue += INDENT;
    lines++;
    const nl = value.indexOf("\n", p);
    if (nl === -1 || nl + 1 > regionEnd) {
      newValue += value.slice(p);
      break;
    }
    newValue += value.slice(p, nl + 1);
    p = nl + 1;
  }

  return {
    value: newValue,
    start: start + INDENT.length,
    end: end + INDENT.length * lines, // 光标前所有加缩进的行都会推移 end
  };
}

/**
 * Shift+Tab：删除选区（或光标所在行）每行行首的一级缩进
 */
export function applyShiftTab(
  value: string,
  start: number,
  end: number,
): EditResult {
  const regionStart = lineStartOf(value, start);
  const selEnd = end > start ? end : start;
  const regionEnd = lineStartOf(value, selEnd);
  const includeLastLine = !(end > start && value[selEnd - 1] === "\n");

  // 收集需要处理的行首位置
  const lineStarts: number[] = [];
  let p = regionStart;
  for (;;) {
    if (p === regionEnd && !includeLastLine) break; // 尾行跳过
    lineStarts.push(p);
    const nl = value.indexOf("\n", p);
    if (nl === -1 || nl + 1 > regionEnd) break;
    p = nl + 1;
  }

  // 从后往前删（避免位置偏移），记录每处删除量
  const removals: Array<{ ls: number; take: number }> = [];
  let newValue = value;
  for (const ls of [...lineStarts].reverse()) {
    let take = 0;
    while (take < INDENT.length && newValue[ls + take] === " ") take++;
    if (take > 0) {
      newValue = newValue.slice(0, ls) + newValue.slice(ls + take);
      removals.push({ ls, take });
    }
  }

  // 光标调整：位于 start/end 之前的删除量
  let newStart = start;
  let newEnd = end;
  for (const { ls, take } of removals) {
    if (ls < start) newStart -= take;
    if (ls < end) newEnd -= take;
  }
  if (start === end) newEnd = newStart;

  return {
    value: newValue,
    start: Math.max(newStart, regionStart),
    end: Math.max(newEnd, regionStart),
  };
}

/**
 * Enter：继承当前行行首缩进（中文写作的换行缩进对齐）
 * 选中文本被替换为换行 + 缩进
 */
export function applyEnterWithIndent(
  value: string,
  start: number,
  end: number,
): EditResult {
  const ls = lineStartOf(value, start);
  const le = value.indexOf("\n", start);
  const line = value.slice(ls, le === -1 ? value.length : le);
  const indent = /^\s*/.exec(line)?.[0] ?? "";
  const newValue = value.slice(0, start) + "\n" + indent + value.slice(end);
  const cursor = start + 1 + indent.length;
  return { value: newValue, start: cursor, end: cursor };
}

/**
 * textarea onKeyDown 统一入口：
 * - Tab → 缩进（Shift+Tab 反缩进），阻止焦点跳出
 * - Enter → 自动继承缩进（Ctrl/Meta+Enter 为保存快捷键，不接管）
 */
export function handleEditorKeyDown(
  e: React.KeyboardEvent<HTMLTextAreaElement>,
  value: string,
  setValue: (v: string) => void,
): void {
  if (e.key !== "Tab" && e.key !== "Enter") return;
  const el = e.currentTarget;
  const { selectionStart, selectionEnd } = el;
  let result: EditResult;
  if (e.key === "Tab") {
    e.preventDefault();
    result = e.shiftKey
      ? applyShiftTab(value, selectionStart, selectionEnd)
      : applyTab(value, selectionStart, selectionEnd);
  } else {
    if (e.ctrlKey || e.metaKey) return;
    e.preventDefault();
    result = applyEnterWithIndent(value, selectionStart, selectionEnd);
  }
  setValue(result.value);
  // 光标位置在 React 重渲染后恢复
  requestAnimationFrame(() => {
    el.selectionStart = result.start;
    el.selectionEnd = result.end;
  });
}
