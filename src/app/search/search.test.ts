import { act, createElement, StrictMode } from "react";
import { createRoot, Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import SearchPage from "./page";

const mocks = vi.hoisted(() => ({
  list: vi.fn(),
  error: vi.fn(),
  push: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: mocks.push }) }));
vi.mock("@/app/components/AuthGuard", () => ({
  AuthGuard: ({ children }: any) => children,
}));
vi.mock("@/lib/toast-utils", () => ({ showError: mocks.error }));
vi.mock("@/lib/api-client", () => ({ recordsApi: { list: mocks.list } }));

let container: HTMLDivElement;
let root: Root;
function deferred() {
  let resolve!: (value: any) => void;
  let reject!: (value: any) => void;
  const promise = new Promise((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}
const record = (id: string) => ({
  id,
  content: `结果-${id}`,
  record_date: "2020-02-29",
  created_at: "2026-11-08T23:00:00Z",
});
const page = (ids: string[], total = ids.length) => ({
  items: ids.map(record),
  total,
});

beforeEach(async () => {
  vi.useFakeTimers();
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  mocks.list.mockReset();
  mocks.error.mockReset();
  mocks.push.mockReset();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () =>
    root.render(createElement(StrictMode, null, createElement(SearchPage))),
  );
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.clearAllTimers();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});
async function input(value: string) {
  const element = container.querySelector("input")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(element, value);
    element.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
async function debounce() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(300);
  });
}
async function click(text: string) {
  const button = Array.from(container.querySelectorAll("button")).find(
    (b) => b.textContent?.trim() === text,
  )!;
  expect(button).toBeDefined();
  await act(async () => button.click());
}

it("输入变化立即作废旧请求，防抖期间也不能回填旧结果", async () => {
  const old = deferred();
  mocks.list
    .mockReturnValueOnce(old.promise)
    .mockResolvedValueOnce(page(["new"]));
  await input("旧查询");
  await debounce();
  await input("新查询");
  await act(async () => old.resolve(page(["old"])));
  expect(container.textContent).not.toContain("结果-old");
  expect(mocks.list).toHaveBeenCalledTimes(1);
  await debounce();
  expect(container.textContent).toContain("结果-new");
  expect(mocks.list).toHaveBeenLastCalledWith("新查询", 20, 0);
});

it("旧请求晚于新请求返回不能覆盖新结果和总数", async () => {
  const old = deferred();
  mocks.list
    .mockReturnValueOnce(old.promise)
    .mockResolvedValueOnce(page(["new"]));
  await input("旧查询");
  await debounce();
  await input("新查询");
  await debounce();
  await act(async () => old.resolve(page(["old"], 100)));
  expect(container.textContent).toContain("结果-new");
  expect(container.textContent).not.toContain("结果-old");
  expect(container.textContent).toContain("共 1 条结果");
});

it.each([false, true])("清空后忽略在途响应（失败=%s）", async (fails) => {
  const pending = deferred();
  mocks.list.mockReturnValueOnce(pending.promise);
  await input("查询");
  await debounce();
  await act(async () =>
    (
      container.querySelector('[aria-label="清空搜索"]') as HTMLButtonElement
    ).click(),
  );
  await act(async () =>
    fails ? pending.reject(new Error("late")) : pending.resolve(page(["old"])),
  );
  await debounce();
  expect(container.textContent).toContain("输入关键词搜索记录");
  expect(container.textContent).not.toContain("结果-old");
  expect(mocks.error).not.toHaveBeenCalled();
  expect(mocks.list).toHaveBeenCalledTimes(1);
});

it("旧请求失败不能结束新请求的加载态或触发错误提示", async () => {
  const old = deferred(),
    current = deferred();
  mocks.list
    .mockReturnValueOnce(old.promise)
    .mockReturnValueOnce(current.promise);
  await input("旧");
  await debounce();
  await input("新");
  await debounce();
  await act(async () => old.reject(new Error("old failure")));
  expect(container.textContent).toContain("搜索中");
  expect(mocks.error).not.toHaveBeenCalled();
  await act(async () => current.resolve(page(["new"])));
  expect(container.textContent).toContain("结果-new");
});

it("卸载后忽略在途失败，不弹出错误", async () => {
  const pending = deferred();
  mocks.list.mockReturnValueOnce(pending.promise);
  await input("查询");
  await debounce();
  await act(async () => root.render(null));
  await act(async () => pending.reject(new Error("after unmount")));
  expect(mocks.error).not.toHaveBeenCalled();
});

it("分页防重复点击、去重结果、显示归属日期并可打开原记录", async () => {
  const pending = deferred();
  mocks.list
    .mockResolvedValueOnce(
      page(
        Array.from({ length: 20 }, (_, i) => String(i)),
        25,
      ),
    )
    .mockReturnValueOnce(pending.promise);
  await input("  查询  ");
  await debounce();
  expect(mocks.list).toHaveBeenNthCalledWith(1, "查询", 20, 0);
  expect(container.textContent).toContain("共 25 条结果，已显示 20 条");
  expect(container.textContent).toContain("2020-02-29");
  expect(container.textContent).not.toContain("2026");
  await click("加载更多");
  await click("加载中...");
  expect(mocks.list).toHaveBeenCalledTimes(2);
  expect(mocks.list).toHaveBeenLastCalledWith("查询", 20, 20);
  expect(container.textContent).toContain("结果-0");
  await act(async () =>
    pending.resolve(page(["19", "20", "21", "22", "23", "24"], 25)),
  );
  expect(container.textContent).toContain("共 25 条结果，已显示 25 条");
  expect(container.textContent?.match(/结果-19/g)).toHaveLength(1);
  expect(container.textContent).not.toContain("加载更多");
  const result = Array.from(container.querySelectorAll("button")).find((b) =>
    b.textContent?.startsWith("结果-24"),
  )!;
  await act(async () => result.click());
  expect(mocks.push).toHaveBeenCalledWith("/record/24");
});

it("切换查询时在途分页不能拼入新结果", async () => {
  const pending = deferred();
  mocks.list
    .mockResolvedValueOnce(page(["first"], 2))
    .mockReturnValueOnce(pending.promise)
    .mockResolvedValueOnce(page(["new"]));
  await input("旧查询");
  await debounce();
  await click("加载更多");
  await input("新查询");
  await debounce();
  await act(async () => pending.resolve(page(["second"], 2)));
  expect(container.textContent).toContain("结果-new");
  expect(container.textContent).not.toContain("结果-first");
  expect(container.textContent).not.toContain("结果-second");
});

it("首次失败明确报错并能重试，不显示无结果", async () => {
  mocks.list
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce(page(["retry"]));
  await input("查询");
  await debounce();
  expect(container.textContent).toContain("搜索失败，尚未获取结果");
  expect(container.textContent).not.toContain("没有找到相关记录");
  await click("重试搜索");
  expect(container.textContent).toContain("结果-retry");
});

it("分页失败保留已有结果，重试同一偏移量", async () => {
  mocks.list
    .mockResolvedValueOnce(page(["first"], 2))
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce(page(["second"], 2));
  await input("查询");
  await debounce();
  await click("加载更多");
  expect(container.textContent).toContain("结果-first");
  expect(container.textContent).toContain("已有结果已保留");
  await click("重试加载");
  expect(mocks.list).toHaveBeenNthCalledWith(2, "查询", 20, 1);
  expect(mocks.list).toHaveBeenNthCalledWith(3, "查询", 20, 1);
  expect(container.textContent).toContain("结果-second");
});
