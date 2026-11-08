import { act, createElement } from "react";
import { createRoot, Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import SettingsPage from "./page";

const mocks = vi.hoisted(() => ({ me: vi.fn(), update: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/app/components/AuthGuard", () => ({
  AuthGuard: ({ children }: any) => children,
}));
vi.mock("@/lib/toast-utils", () => ({ showError: vi.fn(), showInfo: vi.fn() }));
vi.mock("@/lib/api-client", () => ({
  authApi: { me: mocks.me },
  preferencesApi: { update: mocks.update },
  aiApi: { getParams: async () => ({ defaults: {}, overrides: {} }) },
  clearToken: vi.fn(),
}));

let container: HTMLDivElement;
let root: Root;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  mocks.me.mockReset().mockResolvedValue({
    username: "synthetic",
    preferences: { anonymize: false },
  });
  mocks.update.mockReset();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});
async function renderPage() {
  await act(async () => root.render(createElement(SettingsPage)));
}
const privacySwitch = () =>
  container.querySelector('[aria-label="发送前脱敏"]') as HTMLButtonElement;

it("保存携带字段读取值，同页在途请求禁止第二次修改", async () => {
  await renderPage();
  let finish!: (value: any) => void;
  mocks.update.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await act(async () => privacySwitch().click());
  expect(mocks.update).toHaveBeenCalledWith({
    anonymize: true,
    expected: { anonymize: false },
  });
  expect(container.querySelector("fieldset")!.disabled).toBe(true);
  await act(async () => privacySwitch().click());
  expect(mocks.update).toHaveBeenCalledTimes(1);
  await act(async () => finish({ preferences: { anonymize: true } }));
  expect(privacySwitch().getAttribute("aria-checked")).toBe("true");
  expect(container.querySelector("fieldset")!.disabled).toBe(false);
});

it("设置冲突显示服务器值，用户再次操作采用新的读取值", async () => {
  await renderPage();
  mocks.update.mockRejectedValueOnce({
    status: 409,
    data: {
      detail: {
        code: "preferences_conflict",
        preferences: { anonymize: true, sensitive_words: ["新词"] },
      },
    },
  });
  await act(async () => privacySwitch().click());
  expect(privacySwitch().getAttribute("aria-checked")).toBe("true");
  expect(container.textContent).toContain("新词");
  mocks.update.mockResolvedValueOnce({
    preferences: { anonymize: false, sensitive_words: ["新词"] },
  });
  await act(async () => privacySwitch().click());
  expect(mocks.update).toHaveBeenLastCalledWith({
    anonymize: false,
    expected: { anonymize: true },
  });
});

it("设置保存失败恢复已保存状态", async () => {
  await renderPage();
  mocks.update.mockRejectedValueOnce({ status: 503 });
  await act(async () => privacySwitch().click());
  expect(privacySwitch().getAttribute("aria-checked")).toBe("false");
});

it("敏感词冲突保留待添加文字，不覆盖其他页面保存的列表", async () => {
  mocks.me.mockResolvedValue({
    username: "synthetic",
    preferences: { anonymize: true, sensitive_words: ["旧词"] },
  });
  await renderPage();
  const input = container.querySelector(
    'input[placeholder="输入敏感词，回车添加"]',
  ) as HTMLInputElement;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, "我的新词");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  mocks.update.mockRejectedValueOnce({
    status: 409,
    data: {
      detail: {
        code: "preferences_conflict",
        preferences: { anonymize: true, sensitive_words: ["他处词"] },
      },
    },
  });
  const add = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent === "添加",
  )!;
  await act(async () => add.click());
  expect(input.value).toBe("我的新词");
  expect(container.textContent).toContain("他处词");
  expect(mocks.update).toHaveBeenCalledWith({
    sensitive_words: ["旧词", "我的新词"],
    expected: { sensitive_words: ["旧词"] },
  });
});
