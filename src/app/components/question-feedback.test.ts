import { act, createElement } from "react";
import { createRoot, Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { QuestionFeedback } from "./QuestionFeedback";

const api = vi.hoisted(() => ({
  submit: vi.fn(),
  get: vi.fn(),
  compare: vi.fn(),
  receipt: vi.fn(),
}));
vi.mock("@/lib/api-client", () => ({ guidanceFeedbackApi: api }));
let container: HTMLDivElement;
let root: Root;
const saved = vi.fn();
const generated = vi.fn();
const busy = vi.fn();
const response = {
  id: "event",
  guidance_id: "guidance",
  question_index: 0,
  action: "regenerate",
  status: "succeeded",
  request: { rating: "rejected" },
  source_question: { id: "old", text: "上一版问题？", answer: "原来的回答" },
  result_guidance_id: "replacement",
  result_question: { id: "new", text: "新的问题？" },
  revision: 0,
  comparison: null,
  error_code: null,
  guidance: { id: "replacement", questions: [{ text: "新的问题？" }] },
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  api.submit.mockReset().mockResolvedValue(response);
  api.receipt.mockResolvedValue({ saved: true });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});
async function render(previous?: any, generationMetrics?: any) {
  await act(async () =>
    root.render(
      createElement(QuestionFeedback, {
        guidanceId: "guidance",
        questionIndex: 0,
        questionText: "原问题？",
        events: [],
        disabled: false,
        onBusy: busy,
        onSaved: saved,
        onGenerated: generated,
        previous,
        generationMetrics,
      }),
    ),
  );
}

it("首次生成也展示详情入口及已保存的用量", async () => {
  await render(undefined, {
    elapsed_ms: 1200,
    usage_summary: { total_tokens: 15, known_total_tokens: 15 },
  });
  await act(async () => button("查看生成详情").click());
  expect(document.body.textContent).toContain("本组问题生成");
  expect(document.body.textContent).toContain("1.2 秒");
  expect(document.body.textContent).toContain("15");
  expect(document.body.textContent).not.toContain("上一版问题");
});

it("旧问题缺少生成用量时显示暂无记录", async () => {
  await render();
  await act(async () => button("查看生成详情").click());
  expect(document.body.textContent).toContain("暂无记录");
  expect(document.body.textContent).not.toContain("0.0 秒");
});
function button(text: string) {
  const found = [...document.querySelectorAll("button")].find(
    (item) =>
      (item.getAttribute("aria-label") || item.textContent?.trim()) === text,
  );
  expect(found).toBeDefined();
  return found!;
}

it("一键换问题保留中性评价并防止同一轮双击", async () => {
  await render();
  const trigger = button("换一个问题");
  await act(async () => {
    trigger.click();
    trigger.click();
  });
  expect(api.submit).toHaveBeenCalledTimes(1);
  expect(api.submit.mock.calls[0][1]).toMatchObject({
    action: "regenerate",
    rating: null,
    question_text: "原问题？",
  });
  expect(generated).toHaveBeenCalledWith(response);
  expect(api.receipt).toHaveBeenCalledTimes(1);
});

it("网络不确定后复用相同请求标识，避免重复调用", async () => {
  api.submit.mockRejectedValueOnce(new Error("network"));
  await render();
  await act(async () => button("换一个问题").click());
  const firstBody = api.submit.mock.calls[0][1];
  expect(container.textContent).toContain("核对同一次请求");
  await act(async () => button("检查上次请求").click());
  expect(api.submit.mock.calls[1][1]).toEqual(firstBody);
  expect(generated).toHaveBeenCalledTimes(1);
});

it("失败时保存反馈状态并展示可重试的信息", async () => {
  api.submit.mockResolvedValue({
    ...response,
    status: "failed",
    error_code: "output_rejected",
    guidance: null,
  });
  await render();
  await act(async () => button("换一个问题").click());
  expect(container.querySelector('[role="alert"]')?.textContent).toContain(
    "原问题和反馈已保留",
  );
  expect(generated).not.toHaveBeenCalled();
  expect(saved).toHaveBeenCalledTimes(1);
});

it("保留上一版回答并保存明确的新旧比较", async () => {
  api.compare.mockResolvedValue({
    ...response,
    comparison: "old",
    revision: 1,
  });
  await render(response);
  expect(document.body.textContent).not.toContain("原来的回答");
  await act(async () => button("查看上一版与比较").click());
  expect(document.body.textContent).toContain("原来的回答");
  await act(async () => button("上一版更好").click());
  expect(api.compare).toHaveBeenCalledWith("event", "old", 0);
  expect(saved).toHaveBeenCalledWith(
    expect.objectContaining({ comparison: "old" }),
  );
});

it("默认仅展示图标，点踩直接保存且按需展开原因", async () => {
  api.submit.mockResolvedValue({
    ...response,
    action: "rejected",
    status: "recorded",
    guidance: null,
  });
  await render(response);
  expect(container.querySelectorAll("button")).toHaveLength(4);
  expect(container.querySelector("textarea")).toBeNull();
  expect(container.textContent).not.toContain("新版更好");
  await act(async () => button("不适合回答").click());
  expect(api.submit.mock.calls[0][1]).toMatchObject({
    action: "rejected",
    rating: "rejected",
  });
  expect(generated).not.toHaveBeenCalled();
  expect(document.querySelector('[role="dialog"]')).not.toBeNull();
  expect(document.body.textContent).toContain("按反馈换一个");
});

it("愿意回答直接记录作者评价", async () => {
  api.submit.mockResolvedValue({
    ...response,
    action: "accepted",
    status: "recorded",
    guidance: null,
  });
  await render();
  await act(async () => button("愿意回答").click());
  expect(api.submit.mock.calls[0][1]).toMatchObject({
    action: "accepted",
    rating: "accepted",
  });
  expect(generated).not.toHaveBeenCalled();
  expect(container.textContent).toContain("已记录愿意回答");
});
