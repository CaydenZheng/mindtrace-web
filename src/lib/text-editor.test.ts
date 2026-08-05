// src/lib/text-editor.test.ts — 文本编辑增强工具单测
// 覆盖：Tab 单点/多行缩进、Shift+Tab 反缩进、Enter 自动继承缩进、光标位置
import { describe, expect, it } from "vitest";
import {
  applyTab,
  applyShiftTab,
  applyEnterWithIndent,
  trimBlankLines,
  INDENT,
} from "./text-editor";

describe("trimBlankLines（保存前清理）", () => {
  it("首行有缩进：保留缩进不被删除", () => {
    expect(trimBlankLines(`${INDENT}第一行内容\n第二行`)).toBe(
      `${INDENT}第一行内容\n第二行`,
    );
  });

  it("开头空白行：移除，首行缩进保留", () => {
    expect(trimBlankLines(`\n\n  \n${INDENT}第一行内容`)).toBe(
      `${INDENT}第一行内容`,
    );
  });

  it("结尾空白行：移除", () => {
    expect(trimBlankLines(`第一行内容\n\n  \n`)).toBe("第一行内容");
  });

  it("首尾均有空白行：全部移除", () => {
    expect(trimBlankLines(`\n\n第一行\n第二行\n\n`)).toBe("第一行\n第二行");
  });

  it("文本行行尾空格：不受影响（不是空白行）", () => {
    expect(trimBlankLines("第一行  ")).toBe("第一行  ");
  });

  it("全空白内容：清理为空", () => {
    expect(trimBlankLines("  \n  \n")).toBe("");
  });

  it("CRLF 换行同样处理", () => {
    expect(trimBlankLines("\r\n\r\n第一行\r\n\r\n")).toBe("第一行");
  });
});

describe("applyTab（Tab 缩进）", () => {
  it("无选中：光标处插入缩进，光标后移", () => {
    const r = applyTab("abc", 1, 1);
    expect(r.value).toBe(`a${INDENT}bc`);
    expect(r.start).toBe(1 + INDENT.length);
    expect(r.end).toBe(1 + INDENT.length);
  });

  it("多行选中：每行行首加缩进，光标按行数推移", () => {
    const text = "第一行\n第二行\n第三行";
    const r = applyTab(text, 0, text.length);
    expect(r.value).toBe(`${INDENT}第一行\n${INDENT}第二行\n${INDENT}第三行`);
    expect(r.end).toBe(text.length + INDENT.length * 3);
  });

  it("选区以换行结尾：结尾行不参与（不留空缩进行）", () => {
    const text = "第一行\n第二行\n第三行";
    const end = text.indexOf("第三行"); // 选区 = "第一行\n第二行\n"
    const r = applyTab(text, 0, end);
    expect(r.value).toBe(`${INDENT}第一行\n${INDENT}第二行\n第三行`);
    expect(r.end).toBe(end + INDENT.length * 2);
  });
});

describe("applyShiftTab（Shift+Tab 反缩进）", () => {
  it("光标行：删除行首一级缩进，光标前移", () => {
    const text = `${INDENT}abc`;
    const r = applyShiftTab(text, 2, 2);
    expect(r.value).toBe("abc");
    expect(r.start).toBe(0);
  });

  it("多行选区：每行删除一级缩进", () => {
    const text = `${INDENT}第一行\n${INDENT}第二行\n${INDENT}第三行`;
    const r = applyShiftTab(text, 0, text.length);
    expect(r.value).toBe("第一行\n第二行\n第三行");
  });

  it("无缩进的行不受影响", () => {
    const r = applyShiftTab("abc", 1, 1);
    expect(r.value).toBe("abc");
    expect(r.start).toBe(1);
  });

  it("选区以换行结尾：结尾行不参与", () => {
    const text = `${INDENT}第一行\n${INDENT}第二行\n${INDENT}第三行`;
    const end = text.indexOf("\n", text.indexOf("第二行")) + 1; // 选区 = 前两行含换行
    const r = applyShiftTab(text, 0, end);
    expect(r.value).toBe(`第一行\n第二行\n${INDENT}第三行`);
  });
});

describe("applyEnterWithIndent（回车自动缩进）", () => {
  it("有缩进的行：换行后继承缩进", () => {
    const text = `${INDENT}第一行内容`;
    const r = applyEnterWithIndent(text, text.length, text.length);
    expect(r.value).toBe(`${INDENT}第一行内容\n${INDENT}`);
    expect(r.start).toBe(text.length + 1 + INDENT.length);
  });

  it("无缩进的行：普通换行", () => {
    const r = applyEnterWithIndent("abc", 3, 3);
    expect(r.value).toBe("abc\n");
    expect(r.start).toBe(4);
  });

  it("选中文本被替换，光标落在缩进之后", () => {
    // "  ab[选中]cd"：选区 [4,8) = "[选中]"
    const r = applyEnterWithIndent(`${INDENT}ab[选中]cd`, 4, 8);
    expect(r.value).toBe(`${INDENT}ab\n${INDENT}cd`);
    expect(r.start).toBe(4 + 1 + INDENT.length);
  });
});
