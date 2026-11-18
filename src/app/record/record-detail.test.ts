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
  getToken: () =>
    "x." + btoa(JSON.stringify({ sub: "draft-test-user" })) + ".x",
  recordsApi: {
    get: mocks.get,
    neighbors: mocks.neighbors,
    update: mocks.update,
  },
  thinkGuidanceApi: { listByRecord: mocks.guidance },
  guidanceFeedbackApi: { listByRecord: vi.fn().mockResolvedValue([]) },
  echoApi: { listByRecord: mocks.echo },
  aiApi: { generateQuestions: mocks.generate },
  authApi: { me: vi.fn() },
}));

let container: HTMLDivElement;
let root: Root;
const record = (id: string) => ({
  id,
  revision: 0,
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
  localStorage.clear();
  mocks.update.mockReset().mockResolvedValue({});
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
  vi.restoreAllMocks();
});

async function editTitle(value: string) {
  await act(async () =>
    (
      container.querySelector('[title="编辑记录"]') as HTMLButtonElement
    ).click(),
  );
  const input = container.querySelector("input")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

async function clickText(text: string) {
  const button = Array.from(container.querySelectorAll("button")).find(
    (b) => b.textContent?.trim() === text,
  )!;
  expect(button).toBeDefined();
  await act(async () => button.click());
}

it("恢复记录草稿保留原版本，服务器变化时须明确核对", async () => {
  localStorage.setItem(
    "mindtrace-draft:draft-test-user:record:first",
    JSON.stringify({
      title: "未提交标题",
      content: "未提交正文",
      recordDate: "2026-08-01",
      revision: 0,
      savedAt: Date.now(),
    }),
  );
  mocks.get.mockResolvedValue({
    ...record("first"),
    content: "服务器已变化",
    revision: 3,
  });
  await renderPage();
  expect(container.querySelector("textarea")!.value).toBe("未提交正文");
  expect(container.textContent).toContain("服务器已变化");
  await clickText("保存");
  expect(mocks.update).not.toHaveBeenCalled();
  await clickText("已核对，保留我的编辑继续保存");
  vi.spyOn(window, "confirm").mockReturnValue(false);
  await clickText("保存");
  expect(mocks.update.mock.calls[0][1].revision).toBe(3);
  expect(
    localStorage.getItem("mindtrace-draft:draft-test-user:record:first"),
  ).toBeNull();
});

it("离页前编辑已持久化，其他记录不会恢复它", async () => {
  await renderPage();
  await editTitle("离页前最后标题");
  expect(
    JSON.parse(
      localStorage.getItem("mindtrace-draft:draft-test-user:record:first")!,
    ).title,
  ).toBe("离页前最后标题");
  state.id = "second";
  await renderPage();
  expect(container.querySelector("textarea")).toBeNull();
  expect(container.textContent).not.toContain("离页前最后标题");
});

it("取消编辑清除草稿，离页不会重新写入", async () => {
  await renderPage();
  await editTitle("放弃修改");
  await clickText("取消");
  await act(async () => window.dispatchEvent(new Event("pagehide")));
  expect(
    localStorage.getItem("mindtrace-draft:draft-test-user:record:first"),
  ).toBeNull();
});

it("原记录已删除时仍可打开本地编辑草稿并复制，不能提交旧记录", async () => {
  localStorage.setItem(
    "mindtrace-draft:draft-test-user:record:first",
    JSON.stringify({
      title: "删除前的未提交标题",
      content: "仍需保留的输入",
      recordDate: "2026-08-01",
      revision: 0,
      savedAt: Date.now(),
    }),
  );
  mocks.get.mockRejectedValue({ status: 404 });
  await renderPage();
  expect(container.querySelector("textarea")!.value).toBe("仍需保留的输入");
  expect(container.textContent).toContain("记录已删除");
  await clickText("保存");
  expect(mocks.update).not.toHaveBeenCalled();
});

it("过期草稿清除后仍能正常保存新的本地编辑", async () => {
  localStorage.setItem(
    "mindtrace-draft:draft-test-user:record:first",
    JSON.stringify({
      title: "过期",
      content: "过期内容",
      recordDate: "2026-08-01",
      revision: 0,
      savedAt: 1,
    }),
  );
  await renderPage();
  expect(container.querySelector("textarea")).toBeNull();
  await editTitle("新的编辑");
  expect(container.textContent).not.toContain("另一页面已修改草稿");
  expect(
    JSON.parse(
      localStorage.getItem("mindtrace-draft:draft-test-user:record:first")!,
    ).title,
  ).toBe("新的编辑");
});

it("409 保留编辑并展示服务器版本，明确核对后才使用新版本保存", async () => {
  await renderPage();
  vi.spyOn(window, "confirm").mockReturnValue(false);
  await editTitle("我的未保存标题");
  mocks.update.mockRejectedValueOnce({ status: 409 });
  mocks.get.mockResolvedValue({
    ...record("first"),
    title: "他人标题",
    content: "他人新正文",
    revision: 4,
  });
  await clickText("保存");
  expect(container.querySelector("input")!.value).toBe("我的未保存标题");
  expect(container.querySelector("textarea")!.value).toBe("first 内容");
  expect(container.textContent).toContain("他人新正文");
  await clickText("保存");
  expect(mocks.update).toHaveBeenCalledTimes(1);
  await clickText("已核对，保留我的编辑继续保存");
  await clickText("保存");
  expect(mocks.update).toHaveBeenLastCalledWith(
    "first",
    expect.objectContaining({
      revision: 4,
      title: "我的未保存标题",
      content: "first 内容",
    }),
    false,
  );
  expect(window.confirm).toHaveBeenCalledWith(
    expect.stringContaining("取消」仅保留引导"),
  );
});

it("空白正文不发保存请求并保留本地输入", async () => {
  await renderPage();
  await editTitle("仍保留的标题");
  const content = container.querySelector("textarea")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLTextAreaElement.prototype,
      "value",
    )!.set!.call(content, " \n ");
    content.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await clickText("保存");
  expect(mocks.update).not.toHaveBeenCalled();
  expect(content.value).toBe(" \n ");
  expect(container.querySelector("input")!.value).toBe("仍保留的标题");
});

it("仅改正文标题时不重发未修改的旧日期", async () => {
  mocks.get.mockResolvedValue({
    ...record("first"),
    record_date: "2026-99-99",
  });
  await renderPage();
  vi.spyOn(window, "confirm").mockReturnValue(false);
  await editTitle("修正标题");
  await clickText("保存");
  expect(mocks.update).toHaveBeenCalledWith(
    "first",
    {
      revision: 0,
      title: "修正标题",
      content: "first 内容",
    },
    false,
  );
});

it("冲突后获取服务器版本失败仍保留输入，重试读取不自动保存", async () => {
  await renderPage();
  vi.spyOn(window, "confirm").mockReturnValue(false);
  await editTitle("不能丢失的标题");
  mocks.update.mockRejectedValueOnce({ status: 409 });
  mocks.get.mockRejectedValueOnce({ status: 503 });
  await clickText("保存");
  expect(container.querySelector("input")!.value).toBe("不能丢失的标题");
  expect(container.textContent).toContain("重新获取服务器版本");
  mocks.get.mockResolvedValue({ ...record("first"), revision: 2 });
  await clickText("重新获取服务器版本");
  expect(mocks.update).toHaveBeenCalledTimes(1);
  expect(container.querySelector("input")!.value).toBe("不能丢失的标题");
});

it("记录被删除时保留本地编辑并阻止重新保存", async () => {
  await renderPage();
  vi.spyOn(window, "confirm").mockReturnValue(false);
  await editTitle("删除后仍可复制");
  mocks.update.mockRejectedValueOnce({ status: 404 });
  await clickText("保存");
  expect(container.textContent).toContain("记录已删除");
  expect(container.querySelector("input")!.value).toBe("删除后仍可复制");
  await clickText("保存");
  expect(mocks.update).toHaveBeenCalledTimes(1);
});

it("保存等待期间禁止重复提交和继续修改，失败后恢复编辑", async () => {
  await renderPage();
  vi.spyOn(window, "confirm").mockReturnValue(false);
  await editTitle("等待保存的标题");
  let fail!: (value: any) => void;
  mocks.update.mockImplementation(
    () =>
      new Promise((_resolve, reject) => {
        fail = reject;
      }),
  );
  await clickText("保存");
  expect(container.querySelector("input")!.disabled).toBe(true);
  expect(container.querySelector("textarea")!.disabled).toBe(true);
  await clickText("保存中...");
  expect(mocks.update).toHaveBeenCalledTimes(1);
  await act(async () => fail({ status: 503 }));
  expect(container.querySelector("input")!.disabled).toBe(false);
  expect(container.querySelector("input")!.value).toBe("等待保存的标题");
});

async function renderPage() {
  await act(async () =>
    root.render(
      createElement(StrictMode, null, createElement(RecordDetailPage)),
    ),
  );
}

it("回响只展示可核对原文并链接原记录，隐藏旧伪片段和思想家引用", async () => {
  mocks.echo.mockResolvedValue([
    {
      echo_content: "AI 提出的谨慎联系",
      thinker_quote: { thinker: "未经核验的作者", quote: "不能展示的名言" },
      history_snippets: [
        {
          record_id: "history-1",
          date: "2026-08-01",
          title: "历史标题",
          excerpt: "服务器核对的连续原文",
          verified: true,
        },
        { record_id: "fake", date: "1900", excerpt: "模型伪造的历史片段" },
      ],
    },
  ]);
  mocks.guidance.mockResolvedValue([
    {
      ...guidance[0],
      insight_summary: {
        mirror: "本次材料的观察",
        thread: "值得核对的问题？",
        thinker_echo: { thinker: "旧作者", quote: "旧总结名言" },
      },
    },
  ]);
  await renderPage();
  expect(container.textContent).toContain("服务器核对的连续原文");
  expect(
    container.querySelector('a[href="/record/history-1"]')?.textContent,
  ).toContain("历史标题");
  expect(container.textContent).not.toContain("模型伪造的历史片段");
  expect(container.textContent).not.toContain("不能展示的名言");
  expect(container.textContent).not.toContain("旧总结名言");
  expect(container.textContent).toContain("值得继续想的问题");
});

it("历史来源缺失时明确提示，不把旧模型片段渲染为原文", async () => {
  mocks.echo.mockResolvedValue([
    {
      echo_content: "旧回响",
      history_snippets: [{ excerpt: "不可核对的片段" }],
    },
  ]);
  await renderPage();
  expect(container.textContent).toContain("暂无可核对的历史原文");
  expect(container.textContent).not.toContain("不可核对的片段");
});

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
    expect.objectContaining({ title: "编辑后的标题", revision: 0 }),
    true,
  );
  expect(container.textContent).not.toContain("旧问题内容");
  expect(container.textContent).not.toContain("旧回响内容");
  vi.restoreAllMocks();
});
