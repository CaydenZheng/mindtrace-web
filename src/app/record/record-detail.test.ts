import { act, createElement, StrictMode } from "react";
import { createRoot, Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import RecordDetailPage from "./[id]/page";

const state = vi.hoisted(() => ({ id: "first" }));
const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  guidance: vi.fn(),
  echo: vi.fn(),
  neighbors: vi.fn(),
  generate: vi.fn(),
  update: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  useParams: () => ({ id: state.id }),
  useRouter: () => ({ push: vi.fn() }),
}));
vi.mock("@/app/components/AuthGuard", () => ({
  AuthGuard: ({ children }: any) => children,
}));
vi.mock("@/lib/toast-utils", () => ({ showError: vi.fn() }));
vi.mock("@/lib/api-client", () => ({
  recordsApi: {
    get: mocks.get,
    neighbors: mocks.neighbors,
    update: mocks.update,
  },
  thinkGuidanceApi: { listByRecord: mocks.guidance },
  echoApi: { listByRecord: mocks.echo },
  aiApi: { generateQuestions: mocks.generate },
  authApi: { me: vi.fn() },
}));

let container: HTMLDivElement;
let root: Root;
const record = (id: string) => ({
  id,
  title: `${id} 标题`,
  content: `${id} 内容`,
  record_date: "2026-08-01",
  created_at: "2026-08-01T12:00:00Z",
});
const guidance = [
  {
    id: "g1",
    questions: [{ text: "旧问题内容", style: "explore", answer: "旧回答内容" }],
    status: "answered",
  },
];

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  state.id = "first";
  mocks.get.mockImplementation(async (id: string) => record(id));
  mocks.guidance.mockImplementation(async (id: string) =>
    id === "first" ? guidance : [],
  );
  mocks.echo.mockImplementation(async (id: string) =>
    id === "first" ? [{ echo_content: "旧回响内容" }] : [],
  );
  mocks.neighbors.mockResolvedValue({ prev: null, next: null });
  mocks.generate.mockResolvedValue({});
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
  await act(async () =>
    root.render(
      createElement(StrictMode, null, createElement(RecordDetailPage)),
    ),
  );
}

it("切换到无 AI 数据的记录时清掉旧问题、回答和回响", async () => {
  await renderPage();
  expect(container.textContent).toContain("旧问题内容");
  expect(container.textContent).toContain("旧回响内容");
  state.id = "second";
  await renderPage();
  expect(container.textContent).toContain("second 标题");
  expect(container.textContent).not.toContain("旧问题内容");
  expect(container.textContent).not.toContain("旧回答内容");
  expect(container.textContent).not.toContain("旧回响内容");
});

it("先前记录的慢响应不能覆盖新记录", async () => {
  let resolveOld!: (value: any) => void;
  const pending = new Promise((resolve) => {
    resolveOld = resolve;
  });
  mocks.get.mockImplementation((id: string) =>
    id === "first" ? pending : Promise.resolve(record(id)),
  );
  await renderPage();
  state.id = "second";
  await renderPage();
  await act(async () => resolveOld(record("first")));
  expect(container.textContent).toContain("second 标题");
  expect(container.textContent).not.toContain("first 标题");
  expect(container.textContent).not.toContain("旧问题内容");
});

it("编辑并清空引导后，刷新空列表会移除已经显示的 AI 内容", async () => {
  await renderPage();
  mocks.guidance.mockResolvedValue([]);
  mocks.echo.mockResolvedValue([]);
  vi.spyOn(window, "confirm").mockReturnValue(true);
  await act(async () =>
    (
      container.querySelector('[title="编辑记录"]') as HTMLButtonElement
    ).click(),
  );
  const title = container.querySelector("input")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(title, "编辑后的标题");
    title.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const save = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent?.trim() === "保存",
  );
  await act(async () => save!.click());
  expect(mocks.update).toHaveBeenCalledWith(
    "first",
    expect.objectContaining({ title: "编辑后的标题" }),
    true,
  );
  expect(container.textContent).not.toContain("旧问题内容");
  expect(container.textContent).not.toContain("旧回响内容");
  vi.restoreAllMocks();
});
