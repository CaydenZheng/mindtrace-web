import { act, createElement } from "react";
import { createRoot, Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import WritePage from "./page";

const mocks = vi.hoisted(() => ({
  create: vi.fn(),
  push: vi.fn(),
  back: vi.fn(),
  error: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mocks.push, back: mocks.back }),
}));
vi.mock("@/app/components/AuthGuard", () => ({
  AuthGuard: ({ children }: any) => children,
}));
vi.mock("@/lib/api-client", () => ({
  getToken: () => "x." + btoa(JSON.stringify({ sub: "writer" })) + ".x",
  recordsApi: { create: mocks.create },
}));
vi.mock("@/lib/toast-utils", () => ({ showError: mocks.error }));
let node: HTMLDivElement;
let root: Root;
const key = "mindtrace-draft:writer";
beforeEach(async () => {
  vi.clearAllMocks();
  localStorage.clear();
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  node = document.createElement("div");
  document.body.appendChild(node);
  root = createRoot(node);
  await act(async () => root.render(createElement(WritePage)));
});
afterEach(async () => {
  await act(async () => root.unmount());
  node.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
async function input(value: string, selector = "textarea") {
  const element = node.querySelector(selector)!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      selector === "textarea"
        ? HTMLTextAreaElement.prototype
        : HTMLInputElement.prototype,
      "value",
    )!.set!.call(element, value);
    element.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
async function click(label: string) {
  await act(async () =>
    Array.from(node.querySelectorAll("button"))
      .find((b) => b.textContent?.trim() === label)!
      .click(),
  );
}
it("最后一次输入立即保存，卸载重新打开恢复正文及标题", async () => {
  await input("只有标题", "input[type=text]");
  expect(JSON.parse(localStorage.getItem(key)!).title).toBe("只有标题");
  await input("最后一秒的输入");
  await act(async () => {
    window.dispatchEvent(new Event("pagehide"));
  });
  await act(async () => root.unmount());
  root = createRoot(node);
  await act(async () => root.render(createElement(WritePage)));
  expect(node.querySelector("textarea")!.value).toBe("最后一秒的输入");
  expect(node.textContent).toContain("已恢复上次未保存的草稿");
});
it("清空编辑区不会恢复旧正文", async () => {
  await input("要清空的正文");
  await input("");
  expect(localStorage.getItem(key)).toBeNull();
});
it("存储失败明确提示，输入仍保留；后续离页补存可以恢复", async () => {
  const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("quota");
  });
  await input("存储失败也保留");
  expect(node.textContent).toContain("草稿未能保存");
  expect(node.querySelector("textarea")!.value).toBe("存储失败也保留");
  set.mockRestore();
  await act(async () => document.dispatchEvent(new Event("visibilitychange")));
  expect(JSON.parse(localStorage.getItem(key)!).content).toBe("存储失败也保留");
});
it("保存成功后定时/离页事件不会复活草稿，提交期间禁止继续输入", async () => {
  let finish!: (value: any) => void;
  mocks.create.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await input("提交正文");
  await click("保存");
  expect(node.querySelector("textarea")!.disabled).toBe(true);
  await act(async () => finish({ id: "saved" }));
  await act(async () => window.dispatchEvent(new Event("pagehide")));
  expect(localStorage.getItem(key)).toBeNull();
  expect(mocks.push).toHaveBeenCalledWith("/record/saved?auto=1");
});
it("失败保存保留草稿，返回前仍提醒", async () => {
  mocks.create.mockRejectedValue(new Error("offline"));
  await input("离线输入");
  await click("保存");
  expect(JSON.parse(localStorage.getItem(key)!).content).toBe("离线输入");
  vi.spyOn(window, "confirm").mockReturnValue(false);
  await click("返回");
  expect(mocks.back).not.toHaveBeenCalled();
});
it("其他标签已修改草稿时不覆盖它，也不清除它", async () => {
  await input("本页正文");
  localStorage.setItem(
    key,
    JSON.stringify({
      title: "",
      content: "别页正文",
      recordDate: "",
      savedAt: Date.now(),
    }),
  );
  await input("本页继续输入");
  expect(node.textContent).toContain("另一页面已修改草稿");
  expect(JSON.parse(localStorage.getItem(key)!).content).toBe("别页正文");
  await act(async () => window.dispatchEvent(new Event("pagehide")));
  expect(JSON.parse(localStorage.getItem(key)!).content).toBe("别页正文");
});
