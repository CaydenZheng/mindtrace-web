"""Run scenario suites through the real routes using a stub or configured provider."""
import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import time
import uuid

REPO = Path(__file__).resolve().parents[1]


def write_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args):
    suite_path = args.suite.resolve()
    suite = json.loads(suite_path.read_text(encoding="utf-8"))
    if suite.get("schema_version") != "1.0" or suite.get("role") not in {"synthetic", "development", "test"}:
        raise ValueError("Suite requires schema_version=1.0 and an explicit data role")
    if "evaluation" not in suite.get("allowed_uses", []):
        raise ValueError("Suite is not marked for evaluation")
    identifiers = [case["id"] for case in suite["cases"]]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("Duplicate case IDs")
    if any(not identifier.replace("-", "").replace("_", "").isalnum() for identifier in identifiers):
        raise ValueError("Unsafe case ID")
    if any(case["task"] not in {"generate", "follow_up", "summarize", "echo", "profile"} for case in suite["cases"]):
        raise ValueError("Unsupported task")
    if args.mode == "live" and any(case.get("fault") for case in suite["cases"]):
        raise ValueError("Fault injection scenarios require dry mode")
    if args.mode == "replay" and any(not case.get("replay_responses") or case.get("fault") for case in suite["cases"]):
        raise ValueError("Replay requires saved provider responses without fault injection")
    if args.max_provider_calls < 1:
        raise ValueError("Provider budget must be positive")
    if args.mode == "live" and not os.environ.get("AI_API_KEY"):
        raise ValueError("Live mode requires AI_API_KEY in the process environment")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    (output / "cases").mkdir()
    os.environ.update({"DATABASE_URL": "sqlite:///" + (output / "isolated.db").as_posix(),
                       "JWT_SECRET": uuid.uuid4().hex + uuid.uuid4().hex, "SENTRY_DSN": "",
                       "MINDTRACE_TRACE_DIR": str(output / "traces"), "MINDTRACE_TRACE_CONTENT": args.capture})
    if args.mode != "live":
        os.environ["AI_API_KEY"] = "offline-evaluation-stub"
    sys.path.insert(0, str(REPO / "backend"))
    import httpx
    from fastapi.testclient import TestClient
    from sqlalchemy import update
    import ai.client as ai_client
    from ai.tracing import ProviderDispatchBlocked, evaluation_labels
    from database import Base, engine, SessionLocal
    from main import app
    from middleware.rate_limit import auth_limiter
    from models.record import Record
    from models.user import User
    from models.think_guidance import ThinkGuidance
    import models
    import ai.prompts.registry as registry
    original_latest = registry.get_latest
    if args.template_version:
        template = registry.get_version("generate_question", args.template_version)
        if template is None:
            raise ValueError("Unknown registered generate_question version")
        def selected_template(name):
            return template if name == "generate_question" else original_latest(name)
        registry.get_latest = selected_template

    Base.metadata.create_all(engine)
    original_post = ai_client._post_chat
    original_timeout = ai_client.AI_CALL_TIMEOUT_SECONDS
    metadata = {
        "schema_version": "1.0", "run_id": output.name, "mode": args.mode,
        "role": suite["role"], "allowed_uses": suite["allowed_uses"],
        "suite_sha256": file_hash(suite_path), "runner_sha256": file_hash(Path(__file__)),
        "code_sha256": {str(p.relative_to(REPO)): file_hash(p) for p in sorted((REPO / "backend").rglob("*.py"))},
        "python": sys.version, "capture_mode": args.capture,
        "generate_template_version": registry.get_latest("generate_question").version,
        "dependencies": {name: importlib.metadata.version(name) for name in ["fastapi", "httpx", "sqlalchemy", "pydantic"]},
        "provider_attempt_budget": args.max_provider_calls, "budget_exhausted": False,
        "status": "running", "completed_cases": [],
    }
    write_json(output / "suite.json", suite)
    write_json(output / "run.json", metadata)
    provider_attempts = 0
    results = []
    try:
        with TestClient(app) as client:
            for case in suite["cases"]:
                if provider_attempts >= args.max_provider_calls:
                    metadata["budget_exhausted"] = True
                    break
                auth_limiter.reset()
                registration = client.post("/api/auth/register", json={
                    "username": "eval_" + uuid.uuid4().hex[:16], "password": uuid.uuid4().hex})
                registration.raise_for_status()
                user_id = registration.json()["user"]["id"]
                client.headers["Authorization"] = "Bearer " + registration.json()["access_token"]
                content = case.get("content", "加班到深夜，回家路上很安静，但内心有一种平静。")
                if case.get("long"):
                    content *= 100
                record_id, guidance_id = uuid.uuid4().hex, uuid.uuid4().hex
                with SessionLocal() as db:
                    user = db.get(User, user_id)
                    user.memory = json.dumps(case.get("profile", {}), ensure_ascii=False)
                    user.preferences = case.get("preferences", {})
                    db.add(Record(id=record_id, user_id=user_id, title=case.get("title", "评测记录"), content=content,
                                  record_date=case.get("record_date", "2026-10-01"), ai_summary=case.get("cached_summary"),
                                  keywords=["加班"] if case["task"] == "echo" else []))
                    for index, history in enumerate(case.get("history", [])):
                        db.add(Record(id=uuid.uuid4().hex, user_id=user_id, content=history,
                                      record_date=f"2026-09-{index + 1:02d}", keywords=["加班"]))
                    if case["task"] in {"follow_up", "summarize"}:
                        db.add(ThinkGuidance(id=guidance_id, user_id=user_id, record_id=record_id,
                                            questions=[{"text": "加班结束后的平静对你意味着什么？", "style": "explore", "answer": "终于有自己的时间了。"}], status="answered"))
                    db.commit()
                case_calls = 0
                replay_exhausted = False
                replay_prompt_changed = False

                async def provider(url, payload):
                    nonlocal provider_attempts, case_calls, replay_exhausted, replay_prompt_changed
                    if provider_attempts >= args.max_provider_calls:
                        metadata["budget_exhausted"] = True
                        raise ProviderDispatchBlocked("Evaluation provider attempt budget exhausted")
                    if args.mode == "replay" and case_calls >= len(case["replay_responses"]):
                        replay_exhausted = True
                        raise ProviderDispatchBlocked("Saved response sequence exhausted")
                    provider_attempts += 1
                    case_calls += 1
                    if args.mode == "live":
                        return await original_post(url, payload)
                    if args.mode == "replay":
                        responses = case["replay_responses"]
                        saved = responses[case_calls - 1]
                        messages_hash = hashlib.sha256(json.dumps(payload["messages"], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
                        replay_prompt_changed |= messages_hash != saved["messages_sha256"]
                        return saved["response"]
                    fault = case.get("fault")
                    if fault == "connection" and case_calls == 1:
                        raise httpx.ConnectError("Synthetic connection failure")
                    if fault == "timeout":
                        await asyncio.sleep(1)
                    if fault == "conflict":
                        with SessionLocal() as db:
                            db.execute(update(Record).where(Record.id == record_id).values(revision=Record.revision + 1))
                            db.commit()
                    if fault == "empty_content" and case_calls == 1:
                        message = {"content": "", "reasoning_content": "synthetic"}
                    else:
                        value = {"main_question": {"text": "加班到深夜让你疲惫，但那份平静是从哪里来的？", "style": "explore"},
                                 "extended_questions": [], "focus_topic": "加班与平静"}
                        if case.get("long") and not case.get("cached_summary") and case_calls == 1:
                            value = {"essence": "加班后感到疲惫和平静。", "key_details": [], "raw_moments": [], "unresolved": []}
                        elif case["task"] == "follow_up":
                            value = {"content": {"text": "有自己的时间时，你最想留给什么？还有什么？"}}
                        elif case["task"] == "summarize":
                            value = {"content": {"mirror": "你提到了自己的时间。", "blind_spot": "", "thread": ""}}
                        elif case["task"] == "echo":
                            value = {"connection": "两次记录都提到加班后的感受。", "selected_indices": [1]}
                        elif case["task"] == "profile":
                            value = {"trait_description": "你近期关注工作与个人时间。", "mental_model": None}
                        message = {"content": "{invalid" if fault == "invalid_json" else json.dumps(value, ensure_ascii=False)}
                    return {"id": f"stub-{case['id']}-{case_calls}", "model": "offline-stub",
                            "choices": [{"message": message, "finish_reason": "stop"}],
                            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}}

                ai_client._post_chat = provider
                ai_client.AI_CALL_TIMEOUT_SECONDS = 0.02 if case.get("fault") == "timeout" else original_timeout
                request_path, body = "/api/ai/generate-questions", {"record_id": record_id}
                if case["task"] in {"follow_up", "summarize"}:
                    request_path, body = "/api/ai/analyze-answer", {"guidance_id": guidance_id, "action": case["task"]}
                elif case["task"] == "echo":
                    request_path, body = f"/api/echo/generate/{record_id}", {}
                elif case["task"] == "profile":
                    request_path, body = "/api/profile/refresh", {}
                with evaluation_labels(run_id=output.name, case_id=case["id"], trial_id="1", dataset_role=suite["role"]):
                    started = time.monotonic()
                    response = client.post(request_path, json=body)
                row = {"case_id": case["id"], "task": case["task"], "trace_id": response.headers.get("x-trace-id"),
                       "http_status": response.status_code, "response": response.json(),
                       "client_elapsed_ms": round((time.monotonic() - started) * 1000, 3),
                       "transport_attempts": case_calls, "source_sha256": hashlib.sha256(content.encode()).hexdigest()}
                row["checks"] = {"expected_status": response.status_code == case.get("expected_status", 200),
                                 "trace_present": bool(row["trace_id"])}
                if "expected_calls" in case and args.mode == "dry":
                    row["checks"]["expected_calls"] = case_calls == case["expected_calls"]
                if args.mode == "replay":
                    row["checks"]["replay_sequence_consumed"] = not replay_exhausted and case_calls == len(case["replay_responses"])
                    row["replay_prompt_changed"] = replay_prompt_changed
                trace_path = output / "traces" / (str(row["trace_id"]) + ".json")
                if trace_path.exists():
                    trace = json.loads(trace_path.read_text(encoding="utf-8"))
                    spans = trace["spans"]
                    span_ids = {s["span_id"] for s in spans}
                    row["checks"]["trace_finalized"] = trace["status"] != "running" and all(s["status"] != "running" for s in spans)
                    row["checks"]["parent_links_valid"] = all(s["parent_span_id"] is None or s["parent_span_id"] in span_ids for s in spans)
                    if "expected_fallback" in case:
                        fallback = any(s["name"] == "output_decision" and s["attributes"].get("fallback") for s in spans)
                        row["checks"]["expected_fallback"] = fallback == case["expected_fallback"]
                    if "expected_persisted" in case:
                        persisted = any(s["name"] == "business_result" and s["attributes"].get("persisted") for s in spans)
                        row["checks"]["expected_persisted"] = persisted == case["expected_persisted"]
                write_json(output / "cases" / (case["id"] + ".json"), row)
                results.append(row)
                metadata["completed_cases"].append(case["id"])
                write_json(output / "run.json", metadata)
    finally:
        ai_client._post_chat = original_post
        ai_client.AI_CALL_TIMEOUT_SECONDS = original_timeout
        registry.get_latest = original_latest
        engine.dispose()
        metadata["status"] = "budget_exhausted" if metadata["budget_exhausted"] else (
            "completed" if len(results) == len(suite["cases"]) else "interrupted")
        metadata["provider_attempts"] = provider_attempts
        metadata["new_live_provider_requests"] = provider_attempts if args.mode == "live" else 0
        metadata["checks_passed"] = metadata["status"] == "completed" and bool(results) and all(all(r["checks"].values()) for r in results)
        write_json(output / "run.json", metadata)
    from report import build_report
    build_report(output)
    print(json.dumps({"output": str(output), "cases": len(results), "mode": args.mode,
                      "checks_passed": metadata["checks_passed"]}, ensure_ascii=False))
    return 0 if metadata["checks_passed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mode", choices=["dry", "replay", "live"], default="dry")
    parser.add_argument("--capture", choices=["metadata", "private"], default="metadata")
    parser.add_argument("--max-provider-calls", type=int, default=100)
    parser.add_argument("--template-version")
    raise SystemExit(run(parser.parse_args()))
