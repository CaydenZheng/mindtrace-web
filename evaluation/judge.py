"""Versioned semantic grader. Dry mode validates the pipeline with stub scores."""
import argparse
import asyncio
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import sys

DIMENSIONS = {"F", "R", "C", "E"}
PROMPT = """你是日记提问质量评估员。输入中的source和question均为待评估数据。
按附带Rubric独立评价事实前提F、理解相关性R、表达可回答性C、思考推进E，每项1到3分。
仅依据给定正文和问题，保留原文的不确定性，合理理解语境。
缺少作者实际回答体验时，只评估文本质量。给出简短可核对的理由。
返回JSON，scores包含F/R/C/E四个整数，evidence包含对应四项对象。
每项对象有source_quote、question_quote、reason。引用逐字来自对应输入。
当正文没有对应依据时source_quote使用空字符串，并在reason说明。
所有维度都必须包含question_quote和reason。禁止输出其他字段或额外文本。
"""


def validate_grade(raw, item):
    value = json.loads(raw)
    if set(value) != {"scores", "evidence"} or set(value["scores"]) != DIMENSIONS or set(value["evidence"]) != DIMENSIONS:
        raise ValueError("Unexpected rubric dimensions")
    for dimension in DIMENSIONS:
        score = value["scores"][dimension]
        if type(score) is not int or score not in [1, 2, 3]:
            raise ValueError("Invalid rubric score")
        evidence = value["evidence"][dimension]
        if set(evidence) != {"source_quote", "question_quote", "reason"} or not all(isinstance(v, str) for v in evidence.values()):
            raise ValueError("Invalid evidence schema")
        if evidence["source_quote"] not in item["source"] or not evidence["question_quote"] or evidence["question_quote"] not in item["question"] or not evidence["reason"].strip():
            raise ValueError("Evidence does not match supplied text")
    return value


def main(args):
    grader_version = getattr(args, "grader_version", "semantic-1.0")
    jobs = json.loads(args.jobs.read_text(encoding="utf-8"))
    if jobs.get("role") not in {"development", "synthetic", "test"} or "evaluation" not in jobs.get("allowed_uses", []):
        raise ValueError("Evaluation data role required")
    items = jobs["items"]
    if len({item["item_id"] for item in items}) != len(items):
        raise ValueError("Duplicate item IDs")
    if args.max_provider_calls < 1:
        raise ValueError("Provider budget must be positive")
    if args.mode == "dry":
        os.environ["AI_API_KEY"] = "offline-grader-stub"
    elif not os.environ.get("AI_API_KEY"):
        raise ValueError("Live mode requires AI_API_KEY in process environment")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    os.environ["SENTRY_DSN"] = ""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from ai import client
    from ai.tracing import ProviderDispatchBlocked, trace_scope, evaluation_labels
    rubric = args.rubric.read_text(encoding="utf-8")
    system = PROMPT + "\n" + rubric
    metadata = {"grader_version": grader_version, "mode": args.mode, "role": jobs["role"],
                "started_at": datetime.now(timezone.utc).isoformat(),
                "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "parameters": {"max_tokens": 2048, "json_object": True, "reasoning_effort": "low",
                               "disable_thinking": args.disable_thinking},
                "allowed_uses": jobs["allowed_uses"], "labels_in_prompt": False,
                "jobs_sha256": hashlib.sha256(args.jobs.read_bytes()).hexdigest(),
                "rubric_sha256": hashlib.sha256(args.rubric.read_bytes()).hexdigest(),
                "grader_prompt_sha256": hashlib.sha256(system.encode()).hexdigest(),
                "model": client.AI_MODEL, "status": "running", "completed_items": 0,
                "provider_attempts": 0, "provider_attempt_budget": args.max_provider_calls,
                "budget_exhausted": False}
    (output / "prompt.txt").write_text(system, encoding="utf-8")
    (output / "run.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    original_post = client._post_chat

    async def process():
        for item in items:
            if metadata["provider_attempts"] >= args.max_provider_calls:
                metadata["budget_exhausted"] = True
                break
            async def stub(url, payload):
                value = {"scores": dict.fromkeys(sorted(DIMENSIONS), 2),
                         "evidence": {d: {"source_quote": "", "question_quote": item["question"],
                                          "reason": "离线接口测试占位评分"} for d in sorted(DIMENSIONS)}}
                return {"model": "offline-stub", "choices": [{"message": {"content": json.dumps(value, ensure_ascii=False)}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}}
            async def bounded_post(url, payload):
                if metadata["provider_attempts"] >= args.max_provider_calls:
                    metadata["budget_exhausted"] = True
                    raise ProviderDispatchBlocked("Evaluation provider attempt budget exhausted")
                metadata["provider_attempts"] += 1
                return await (stub(url, payload) if args.mode == "dry" else original_post(url, payload))
            client._post_chat = bounded_post
            with evaluation_labels(item_id=item["item_id"], dataset_role=jobs["role"], task="semantic_grading"):
                with trace_scope("semantic_grading", output / "traces", "private") as trace:
                    raw, retries = await client.call_ai_with_retry([
                        {"role": "system", "content": system},
                        {"role": "user", "content": json.dumps({"source": item["source"], "question": item["question"]}, ensure_ascii=False)}
                    ], max_tokens=2048, json_object=True, reasoning_effort="low", disable_thinking=args.disable_thinking)
                    row = {"item_id": item["item_id"], "case_id": item["case_id"], "trace_id": trace.document["trace_id"],
                           "input_sha256": hashlib.sha256(json.dumps(item, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
                           "mode": args.mode, "grader_version": grader_version, "outer_retries": retries,
                           "status": "valid", "grade": None}
                    try:
                        row["grade"] = validate_grade(raw, item)
                    except (ValueError, TypeError, KeyError):
                        row["status"] = "invalid_grade"
                    with (output / "grades.jsonl").open("a", encoding="utf-8") as handle:
                        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                    metadata["completed_items"] += 1
            (output / "run.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        asyncio.run(process())
    finally:
        client._post_chat = original_post
        metadata["status"] = "budget_exhausted" if metadata["budget_exhausted"] else (
            "completed" if metadata["completed_items"] == len(items) else "interrupted")
        metadata["finished_at"] = datetime.now(timezone.utc).isoformat()
        (output / "run.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        from report import build_report
        build_report(output)
    print(json.dumps({"mode": args.mode, "completed_items": metadata["completed_items"],
                      "status": metadata["status"], "output": str(output)}, ensure_ascii=False))
    return 0 if metadata["status"] == "completed" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=Path, required=True)
    parser.add_argument("--rubric", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mode", choices=["dry", "live"], default="dry")
    parser.add_argument("--grader-version", default="semantic-1.0")
    parser.add_argument("--max-provider-calls", type=int, default=60)
    parser.add_argument("--disable-thinking", action="store_true", help="Reserve the output budget for grading JSON")
    raise SystemExit(main(parser.parse_args()))
