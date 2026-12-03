"""Exercise the project API, actual OpenJudge runner, and SQLite queue offline."""

import asyncio
import json

import pytest
from sqlalchemy import update
from sqlalchemy.orm import sessionmaker

from ai import client as ai_client
from evaluations import experiments
from evaluations.judge import Depth, InvalidObservation, assess, evidence_index, offline_fixture
from evaluations.store import claim
from evaluations.worker import run_next
from models.evaluation import EvaluationRun

BASE = "/api/evaluations"


def demo(client):
    response = client.post(BASE + "/datasets/demo")
    assert response.status_code == 201, response.text
    return response.json()["id"]


def submit(client, **fields):
    response = client.post(BASE + "/runs", json=fields)
    assert response.status_code == 202, response.text
    return response.json()["id"]


def detail(client, run):
    response = client.get(f"{BASE}/runs/{run}")
    assert response.status_code == 200, response.text
    return response.json()


def drain(engine):
    assert asyncio.run(run_next(sessionmaker(bind=engine)))


def test_frozen_judge_run_and_exact_replay(auth_client, db_engine):
    options = {"operation_id": "initial", "dataset_id": demo(auth_client), "partition": "calibration", "repetitions": 2}
    run = submit(auth_client, **options)
    assert submit(auth_client, **options) == run
    assert auth_client.post(BASE + "/runs", json=options | {"repetitions": 3}).status_code == 409
    drain(db_engine)
    computed = detail(auth_client, run)
    assert computed["status"] == "completed", computed
    assert computed["provider_calls"] == 0
    assert computed["result"]["groups_valid"] == 4
    assert computed["result"]["scores"]["a"] == {
        "planned": 12, "labeled": 12, "matched": 8, "valid": 12, "insufficient": 4,
        "common_valid_labeled": 0, "common_valid_matched": 0, "repeat_planned": 6,
        "repeat_comparable": 6, "repeat_agreed": 6,
    }
    assert {task["payload"]["group"] for task in computed["tasks"]} == {"grounding", "clarity"}
    copy = submit(auth_client, operation_id="replay", mode="replay", replay_run_id=run)
    drain(db_engine)
    replay = detail(auth_client, copy)
    assert replay["status"] == "completed", replay
    assert replay["provider_calls"] == 0
    assert replay["result"]["scores"] == computed["result"]["scores"]


def test_single_rule_ablation_and_label_revision(auth_client, db_engine):
    dataset = demo(auth_client)
    base = auth_client.get(BASE + "/assets/judge/builtin-stepwise").json()["payload"]
    rules = base["rules"] | {"ambiguous_reference": base["rules"]["ambiguous_reference"] + " 保留证据位置。"}
    judge = auth_client.post(BASE + "/judges", json={"title": "指代候选", "rules": rules}).json()["id"]
    request = {"operation_id": "ablation", "experiment": "ablation", "dataset_id": dataset,
               "judge_ids": ["builtin-stepwise", judge], "focus_rule": "ambiguous_reference", "partition": "calibration"}
    assert auth_client.post(BASE + "/runs", json=request | {"focus_rule": "wording_clarity"}).status_code == 422
    run = submit(auth_client, **request)
    drain(db_engine)
    report = detail(auth_client, run)
    assert report["status"] == "completed", report
    assert len(report["tasks"]) == 2
    assert {tuple(task["payload"]["rules"]) for task in report["tasks"]} == {("ambiguous_reference",)}
    assert report["result"]["scores"]["a"]["common_valid_matched"] == 1
    response = auth_client.post(f"{BASE}/runs/{run}/reviews", json={
        "case_id": "cal-1", "expected": {"ambiguous_reference": "fail"}, "reason": "复核档案测试",
    })
    assert response.status_code == 201, response.text
    assert response.json()["previous_expected"]["ambiguous_reference"] == "pass"
    revision_id = response.json()["dataset_revision_id"]
    assert revision_id != dataset
    recomputed = auth_client.post(f"{BASE}/runs/{run}/recompute", json={"dataset_id": revision_id})
    assert recomputed.status_code == 200
    assert recomputed.json()["scores"]["a"]["matched"] == 0
    assert detail(auth_client, run)["result"]["scores"]["a"]["matched"] == 1


def test_retries_fail_closed_and_add_regression_history(auth_client, db_engine, monkeypatch):
    original = experiments.offline_fixture
    monkeypatch.setattr(experiments, "offline_fixture", lambda group, case: (
        "invalid" if group == "clarity" else original(group, case)))
    run = submit(auth_client, operation_id="failed", dataset_id=demo(auth_client), partition="calibration")
    drain(db_engine)
    report = detail(auth_client, run)
    assert report["status"] == "blocked", report
    assert report["result"]["scores"] == {}
    task = next(task for task in report["tasks"] if task["status"] == "failed")
    attempts = auth_client.get(f"{BASE}/runs/{run}/tasks/{task['id']}/attempts").json()
    assert len(attempts) == 4
    assert all(attempt["request"] == attempts[0]["request"] for attempt in attempts)
    assert len({attempt["regression_id"] for attempt in attempts}) == 1
    assert len(auth_client.get(BASE + "/regressions").json()) == 1
    monkeypatch.setattr(experiments, "offline_fixture", original)
    response = auth_client.post(f"{BASE}/runs/{run}/retry", json={"operation_id": "failure-retry"})
    assert response.status_code == 202, response.text
    drain(db_engine)
    retried = detail(auth_client, response.json()["id"])
    assert retried["status"] == "completed"
    reused = next(task for task in retried["tasks"] if task["payload"]["group"] == "grounding")
    history = auth_client.get(f"{BASE}/runs/{retried['id']}/tasks/{reused['id']}/attempts").json()
    assert history[0]["trace"]["source_attempt_id"]
    regression = submit(auth_client, operation_id="regression", experiment="validation_regression")
    drain(db_engine)
    result = detail(auth_client, regression)
    assert result["status"] == "completed"
    assert result["result"]["validation_only"]


def test_autorubric_learning_and_generation_comparison(auth_client, db_engine):
    dataset = demo(auth_client)
    learning = submit(auth_client, operation_id="learn", dataset_id=dataset, experiment="autorubric")
    drain(db_engine)
    result = detail(auth_client, learning)
    assert result["status"] == "completed", result
    assert all(result["result"]["controls"].values())
    assert {row["method"] for row in result["result"]["comparisons"] if row["winner"]} == {"manual", "simple", "iterative"}
    assert len(result["result"]["candidates"]) == 1
    source = next(task for task in result["tasks"] if task["stage"] == "auto_source_trajectory")
    rounds = source["result"]["rounds"]
    assert len(rounds) == 2 and rounds[0]["predicted"]["winner"] != source["result"]["expected"]
    held_out = next(task for task in result["tasks"] if task["stage"] == "auto_holdout_manual")
    attempt = auth_client.get(f"{BASE}/runs/{learning}/tasks/{held_out['id']}/attempts").json()[0]
    assert "多年以前" not in str(attempt["request"])
    assert "label_rank" not in str(attempt["request"])
    comparison = submit(auth_client, operation_id="generate", dataset_id=dataset,
                        partition="development_selection", experiment="generation_ab")
    drain(db_engine)
    results = detail(auth_client, comparison)
    assert results["status"] == "completed", results
    assert results["result"]["groups_valid"] == 4
    assert len(results["result"]["generated"]) == 2
    blind_result = auth_client.get(f"{BASE}/runs/{comparison}/blind/hold-1").json()
    assert len(blind_result["choices"]) == 2 and "arm" not in blind_result
    response = auth_client.post(f"{BASE}/runs/{comparison}/reviews", json={
        "case_id": "hold-1", "preference": "left", "reason": "可回答",
    })
    assert response.status_code == 201
    assert auth_client.get(f"{BASE}/runs/{comparison}/report").status_code == 200


def test_run_owner_cancel_and_live_requires_authorization(auth_client, db_engine):
    dataset = demo(auth_client)
    run = submit(auth_client, operation_id="cancel", dataset_id=dataset, partition="calibration")
    assert auth_client.post(f"{BASE}/runs/{run}/cancel").json()["status"] == "cancelled"
    assert claim(sessionmaker(bind=db_engine)) is None
    rejected = auth_client.post(BASE + "/runs", json={"operation_id": "live", "dataset_id": dataset, "mode": "live"})
    assert rejected.status_code == 422
    other = auth_client.post("/api/auth/register", json={"username": "second", "password": "secret123"}).json()
    auth_client.headers["Authorization"] = "Bearer " + other["access_token"]
    assert auth_client.get(f"{BASE}/runs/{run}").status_code == 404
    assert auth_client.get(f"{BASE}/assets/dataset/{dataset}").status_code == 404


def test_worker_recovers_unknown_attempt_without_dispatch_again(auth_client, db_engine):
    run = submit(auth_client, operation_id="resume", dataset_id=demo(auth_client), partition="calibration")
    factory = sessionmaker(bind=db_engine)
    store = claim(factory)
    assert store.run_id == run and claim(factory) is None
    original = store.plan["cases"][0]
    case = {key: original[key] for key in ("id", "group_id", "diary", "question", "expected")}
    item = experiments.judge_item(case, store.plan["judges"][0], "a", 1, "grounding",
                                  ["premise_grounding", "source_consistency"])
    task_id, _, _ = store.prepare_task(item["key"], "judge", item)
    store.start_attempt(task_id, {"messages": []})
    with factory.begin() as db:
        db.execute(update(EvaluationRun).where(EvaluationRun.id == run).values(lease_until=0))
    drain(db_engine)
    result = detail(auth_client, run)
    assert result["status"] == "blocked"
    rows = auth_client.get(f"{BASE}/runs/{run}/tasks/{task_id}/attempts").json()
    assert len(rows) == 1 and rows[0]["status"] == "unknown"
    assert result["result"]["groups_valid"] == 1


def test_provider_budget_is_reserved_per_dispatch_with_mock_transport(auth_client, db_engine, monkeypatch):
    monkeypatch.setenv("MINDTRACE_EVALUATION_LIVE", "1")
    monkeypatch.setattr(ai_client, "AI_API_KEY", "offline-key")
    monkeypatch.setattr(ai_client, "AI_BASE_URL", "https://api.deepseek.com/v1")
    sent = []

    async def provider(url, payload):
        sent.append(payload)
        return {"choices": [{"message": {"content": json.dumps({
            "coverage": "no_claims", "claims": [], "reason": "离线模拟",
        })}}], "usage": {"total_tokens": 56}}

    monkeypatch.setattr(ai_client, "_post_chat", provider)
    run = submit(auth_client, operation_id="mock-budget", dataset_id=demo(auth_client), partition="calibration",
                 mode="live", live_confirmed=True, max_provider_calls=1)
    drain(db_engine)
    result = detail(auth_client, run)
    assert result["status"] == "blocked"
    assert result["provider_calls"] == len(sent) == 1
    assert sent[0]["thinking"] == {"type": "disabled"}
    assert result["result"]["usage"]["known_total_tokens"] == 56


def test_depth_schema_requires_diary_refs_for_the_decoded_observation():
    case = {"diary": "演讲时我一直看提纲。", "question": "怎样准备，才敢放下提纲？"}
    value = json.loads(offline_fixture("clarity", case))
    value["depth"].update(
        main_question=case["question"], blocker=None, a=case["diary"], b="作者依赖提纲",
        c="找出敢放下提纲的准备标准", has_increment=True, supported_scope=True,
    )
    del value["depth"]["diary_refs"]
    assert "diary_refs" in Depth.model_json_schema()["required"]
    with pytest.raises(InvalidObservation, match=r"depth.diary_refs:missing"):
        assess("clarity", case, json.dumps(value))
    value["depth"]["diary_refs"] = ["d1"]
    result = assess("clarity", case, json.dumps(value))
    assert result["labels"]["reflection_stalls"] == "pass"
    assert result["observations"]["depth"]["diary_evidence"] == {"d1": case["diary"]}


@pytest.mark.parametrize("comma", ["，", ","])
def test_question_commas_create_separate_evidence_refs(comma):
    diary = "现场问答取消了，学生会后追问。"
    question = f"现场问答照常进行了{comma}要是再讲一次{comma}你想用什么办法知道大家听懂了？"
    assert evidence_index(diary, question) == {
        "q1": f"现场问答照常进行了{comma}",
        "q2": f"要是再讲一次{comma}",
        "q3": "你想用什么办法知道大家听懂了？",
        "d1": diary,
    }
