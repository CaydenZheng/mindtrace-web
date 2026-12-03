"""Owned evaluation datasets, runs, reports, and human reviews."""

import json
import os
from html import escape
from typing import Literal
from urllib.parse import urlparse
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ai import client
from ai.anonymize import get_sensitive_words
from ai.prompts.registry import list_versions
from database import get_db
from evaluations.feedback import from_feedback
from evaluations.judge import EXAMPLES, PROTOCOL, RULE_NAMES, RULE_IDS
from evaluations.plans import (
    BUILTIN, DatasetInput, Input, JudgeInput, Outcome, Partition, PROTOCOL_REVISION, RunInput,
    asset_dict, build_plan, fingerprint, implementation_signature, now,
)
from evaluations.store import ACTIVE, FINISHED
from middleware.auth import get_current_user
from models.evaluation import (
    EvaluationAsset, EvaluationAttempt, EvaluationRegression, EvaluationReview, EvaluationRun, EvaluationTask,
)
from models.user import User

router = APIRouter(prefix="/api/evaluations", tags=["评测工作台"])


class Group(Input):
    group_id: str = Field(min_length=1, max_length=200)
    partition: Partition


class FeedbackDataset(Input):
    title: str = Field(min_length=1, max_length=180)
    records: dict[str, Group] = Field(min_length=1, max_length=500)
    reviewed_feedback_context_ids: list[str] = Field(default_factory=list)


class ReviewInput(Input):
    case_id: str
    trial: int = Field(default=1, ge=1)
    preference: Literal["left", "right", "tie", "both_bad"] | None = None
    expected: dict[str, Outcome] | None = None
    reason: str = Field(min_length=1, max_length=2000)


class JudgeRelease(Input):
    validation_run_id: str
    reason: str = Field(min_length=1, max_length=2000)


class GenerationDecision(Input):
    arm: Literal["a", "b", "keep_current"]
    reason: str = Field(min_length=1, max_length=2000)


class Recompute(Input):
    dataset_id: str


def owned_asset(db, owner, asset_id, kind):
    result = db.scalar(select(EvaluationAsset).filter_by(id=asset_id, owner_id=owner, kind=kind))
    if result is None:
        raise HTTPException(404, "找不到该版本")
    return result


def owned_run(db, owner, run_id):
    result = db.scalar(select(EvaluationRun).filter_by(id=run_id, owner_id=owner))
    if result is None:
        raise HTTPException(404, "找不到该评测运行")
    return result


def put_asset(db, owner, kind, title, payload, parent_id=None):
    asset = EvaluationAsset(id=uuid4().hex, owner_id=owner, kind=kind, title=title, parent_id=parent_id,
                            fingerprint=fingerprint(payload), payload=payload, created_at=now())
    db.add(asset)
    db.flush()
    return asset_dict(asset)


def run_info(run):
    plan = run.plan
    total = len(plan.get("cases", plan.get("regressions", [])))
    return {"id": run.id, "status": run.status, "experiment": plan["experiment"], "mode": plan["mode"],
            "dataset": plan.get("dataset"), "judges": [{"id": j["id"], "title": j["title"]} for j in plan["judges"]],
            "focus_rule": plan["focus_rule"], "cases": total, "repetitions": plan["repetitions"],
            "provider_calls": run.provider_calls, "max_provider_calls": plan["max_provider_calls"],
            "cancel_requested": run.cancel_requested, "created_at": run.created_at,
            "updated_at": run.updated_at, "error": run.error}


def live_available():
    url = urlparse(client.AI_BASE_URL)
    return bool(os.getenv("MINDTRACE_EVALUATION_LIVE") == "1" and client.AI_API_KEY
                and url.scheme == "https" and url.hostname == "api.deepseek.com")


def check_live(request):
    if request.mode == "live" and (not live_available() or not request.live_confirmed or request.max_provider_calls < 1):
        raise HTTPException(422, "真实调用需要启用评测出站、确认本次材料并设定正数请求预算")


def released(db, owner, judge_id):
    return db.scalar(select(EvaluationAsset).filter_by(owner_id=owner, kind="judge_release")
                     .where(EvaluationAsset.payload["judge_id"].as_string() == judge_id)) is not None


def judge_profile(db, owner, judge_id):
    return BUILTIN if judge_id == BUILTIN["id"] else asset_dict(owned_asset(db, owner, judge_id, "judge"))


@router.get("/options")
def options(user: User = Depends(get_current_user)):
    return {"rules": RULE_NAMES, "generation_versions": [item.version for item in list_versions("generate_question")],
            "live_available": live_available()}


@router.get("/assets")
def assets(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.scalars(select(EvaluationAsset).filter_by(owner_id=user.id)
                     .order_by(EvaluationAsset.created_at.desc())).all()
    return [{**{key: value for key, value in asset_dict(row).items() if key != "payload"},
             "case_count": len(row.payload.get("cases", [])), "status": row.payload.get("status")}
            for row in rows] + [{key: value for key, value in BUILTIN.items() if key != "payload"}]


@router.get("/assets/{kind}/{asset_id}")
def asset(kind: Literal["dataset", "judge", "candidate"], asset_id: str,
          db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if kind == "judge":
        return judge_profile(db, user.id, asset_id)
    return asset_dict(owned_asset(db, user.id, asset_id, kind))


@router.post("/datasets", status_code=201)
def datasets(body: DatasetInput, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    result = put_asset(db, user.id, "dataset", body.title, body.model_dump(mode="json"))
    db.commit()
    return result


@router.post("/datasets/from-feedback", status_code=201)
def feedback_dataset(body: FeedbackDataset, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        dataset, skipped = from_feedback(db, user.id, body.title, body.records, set(body.reviewed_feedback_context_ids))
    except ValueError as error:
        raise HTTPException(422, "没有可用成对反馈，或事件分组不一致") from error
    result = put_asset(db, user.id, "dataset", dataset.title, dataset.model_dump(mode="json"))
    db.commit()
    return result | {"quarantined": skipped}


@router.post("/judges", status_code=201)
def judges(body: JudgeInput, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    parent = judge_profile(db, user.id, body.parent_id) if body.parent_id else BUILTIN
    payload = {"rules": body.rules, "examples": (body.examples if body.examples is not None else
               parent["payload"].get("examples", EXAMPLES)), "protocol": PROTOCOL,
               "prompt_version": parent["payload"]["prompt_version"],
               "learning_runs": parent["payload"].get("learning_runs", [])}
    if body.candidate_run_id:
        source = owned_run(db, user.id, body.candidate_run_id)
        candidate = next((row for row in (source.result or {}).get("candidates", [])
                          if row["id"] == body.candidate_id and row["boundary_passed"]), None)
        if candidate is None:
            raise HTTPException(422, "找不到通过合成边界检查的候选规则")
        payload["learning_runs"] = [*payload["learning_runs"], source.id]
        payload["candidate_id"] = candidate["id"]
    result = put_asset(db, user.id, "judge", body.title, payload,
                       parent["id"] if parent["id"] != BUILTIN["id"] else None)
    db.commit()
    return result


@router.post("/judges/{judge_id}/release", status_code=201)
def release_judge(judge_id: str, body: JudgeRelease, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    judge = judge_profile(db, user.id, judge_id)
    run = owned_run(db, user.id, body.validation_run_id)
    plan = run.plan
    coverage = {key for case in plan.get("cases", []) for key in case["expected"]}
    if (run.status != "completed" or plan["experiment"] != "judge" or plan["mode"] != "live"
            or not run.result.get("gate_open") or {case["partition"] for case in plan["cases"]} != {"independent"}
            or plan["judges"][0]["fingerprint"] != judge["fingerprint"] or coverage != set(RULE_IDS)):
        raise HTTPException(422, "启用需要该评委完成的真实独立验证，覆盖六条规则并通过校验")
    independent_groups = {case["group_id"] for case in plan["cases"]}
    independent_texts = {case["diary"] for case in plan["cases"]}
    for source_id in judge["payload"].get("learning_runs", []):
        source = owned_run(db, user.id, source_id)
        seen = [case for case in source.plan["cases"] if case["partition"] != "independent"]
        if any(case["group_id"] in independent_groups or case["diary"] in independent_texts for case in seen):
            raise HTTPException(422, "独立验证与该规则的开发数据重叠")
    result = put_asset(db, user.id, "judge_release", judge["title"], {
        "judge_id": judge["id"], "status": "active", "validation_run_id": run.id,
        "judge_fingerprint": judge["fingerprint"], "reason": body.reason,
    }, judge["id"] if judge["id"] != BUILTIN["id"] else None)
    db.commit()
    return result


def demo_rows():
    return [
        {"id": "cal-1", "group_id": "cal", "diary": "昨天下班前我搬了花盆，因为阳台可能结霜。",
         "question": "下次遇到这种天气，你会用什么迹象判断是否该提前搬花盆？",
         "expected": {"premise_grounding": "pass", "source_consistency": "pass", "ambiguous_reference": "pass",
                      "wording_clarity": "pass", "reflection_stalls": "pass", "reflection_overreach": "pass"}},
        {"id": "learn-1", "group_id": "garden", "partition": "development_discovery",
         "diary": "搬花盆后我才发现窗边还能腾出一个角落。以前一直不舍得换摆法。",
         "question": "哪个变化让你想继续试试新的摆法？", "preference": "a",
         "variants": {"a": {"question": "哪个变化让你想继续试试新的摆法？", "acceptance": "accepted"},
                      "b": {"question": "你去年搬家时为什么丢掉以前的花盆？", "acceptance": "rejected"}}},
        {"id": "learn-2", "group_id": "train", "partition": "development_discovery",
         "diary": "回家时试了不同的地铁线路。多花五分钟，但一路都能坐着。",
         "question": "什么情况下你愿意用五分钟换一个座位？", "preference": "a",
         "variants": {"a": {"question": "什么情况下你愿意用五分钟换一个座位？", "acceptance": "accepted"},
                      "b": {"question": "地铁误点害你迟到后，你决定怎么办？", "acceptance": "rejected"}}},
        {"id": "hold-1", "group_id": "bread", "partition": "development_selection",
         "diary": "朋友送了我一块面包。我把一半留到第二天，发现烤过以后更好吃。",
         "question": "什么细节让你觉得留到第二天值得？", "preference": "b",
         "variants": {"a": {"question": "朋友把你烤坏的面包退回来时，你觉得尴尬吗？", "acceptance": "rejected"},
                      "b": {"question": "什么细节让你觉得留到第二天值得？", "acceptance": "accepted"}}},
    ]


@router.post("/datasets/demo", status_code=201)
def demo(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return datasets(DatasetInput(title="离线演练合成数据", origin="synthetic", cases=demo_rows()), db, user)


@router.get("/runs")
def runs(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return [run_info(row) for row in db.scalars(select(EvaluationRun).filter_by(owner_id=user.id)
                                              .order_by(EvaluationRun.created_at.desc()).limit(100))]


@router.post("/runs", status_code=202)
def start(body: RunInput, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    requested = body.model_dump(mode="json")
    old = db.scalar(select(EvaluationRun).filter_by(owner_id=user.id, operation_id=body.operation_id))
    if old is not None:
        if old.requested != requested:
            raise HTTPException(409, "同一个操作 ID 已用于不同配置")
        return run_info(old)
    check_live(body)
    try:
        if body.mode == "replay":
            source = owned_run(db, user.id, body.replay_run_id or "")
            if source.status not in FINISHED:
                raise ValueError("回放需要已经结束的原运行")
            plan = source.plan | {"reuse_run_id": None, "replay_run_id": source.id,
                                  "mode": "replay", "max_provider_calls": 0}
        elif body.experiment == "validation_regression":
            lookup = select(EvaluationRegression).filter_by(owner_id=user.id)
            if body.failure_code:
                lookup = lookup.filter_by(error_code=body.failure_code)
            regressions = []
            for row in db.scalars(lookup.order_by(EvaluationRegression.created_at)):
                frozen_judge = row.payload["judge"]
                current = frozen_judge["payload"] | {"protocol": PROTOCOL}
                judge = frozen_judge | {"payload": current, "fingerprint": fingerprint(current)}
                regressions.append(row.payload | {"judge": judge})
            if not regressions:
                raise ValueError("这个范围内还没有校验回归任务")
            plan = requested | {"regressions": regressions, "judges": [], "origin": "synthetic",
                                "model": client.AI_MODEL, "revision": PROTOCOL_REVISION, "implementation": implementation_signature()}
        else:
            dataset = asset_dict(owned_asset(db, user.id, body.dataset_id or "", "dataset"))
            profiles = [judge_profile(db, user.id, ident) for ident in body.judge_ids]
            if (body.mode == "live" and body.experiment == "generation_ab"
                    and not released(db, user.id, profiles[0]["id"])):
                raise ValueError("真实生成对照需要已验收的评委版本")
            plan = build_plan(body, dataset, profiles, get_sensitive_words(user))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return enqueue(db, user.id, body.operation_id, requested, plan)


def enqueue(db, owner, key, requested, plan):
    run = EvaluationRun(id=uuid4().hex, owner_id=owner, operation_id=key, requested=requested,
                        status="queued", plan=plan, provider_calls=0, created_at=now(), updated_at=now())
    db.add(run)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(EvaluationRun).filter_by(owner_id=owner, operation_id=key))
        if existing is None or existing.requested != requested:
            raise HTTPException(409, "同一个操作 ID 已用于不同配置")
        return run_info(existing)
    return run_info(run)


@router.post("/runs/{run_id}/retry", status_code=202)
def retry(run_id: str, body: RunInput, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    source = owned_run(db, user.id, run_id)
    if source.status not in FINISHED or source.status == "completed" or source.plan["mode"] != body.mode:
        raise HTTPException(409, "重跑需要同模式的失败或取消运行")
    check_live(body)
    plan = source.plan | {"reuse_run_id": source.id, "max_provider_calls": body.max_provider_calls}
    return enqueue(db, user.id, body.operation_id, body.model_dump(mode="json") | {"retry_of": run_id}, plan)


@router.post("/runs/{run_id}/cancel")
def cancel(run_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    run = owned_run(db, user.id, run_id)
    db.execute(update(EvaluationRun).where(EvaluationRun.id == run.id, EvaluationRun.status == "queued")
               .values(status="cancelled", cancel_requested=True, updated_at=now()))
    db.execute(update(EvaluationRun).where(EvaluationRun.id == run.id, EvaluationRun.status == "running")
               .values(cancel_requested=True, updated_at=now()))
    db.commit()
    return run_info(run)


@router.get("/runs/{run_id}")
def detail(run_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    run = owned_run(db, user.id, run_id)
    tasks = db.scalars(select(EvaluationTask).filter_by(run_id=run.id)).all()
    return run_info(run) | {"result": run.result, "frozen_plan": run.plan,
                            "tasks": [{"id": task.id, "stage": task.stage, "status": task.status,
                                       "payload": task.payload, "result": task.result} for task in tasks]}


@router.get("/runs/{run_id}/tasks/{task_id}/attempts")
def attempts(run_id: str, task_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    owned_run(db, user.id, run_id)
    rows = db.scalars(select(EvaluationAttempt).join(EvaluationTask).where(
        EvaluationTask.run_id == run_id, EvaluationTask.id == task_id).order_by(EvaluationAttempt.number)).all()
    return [{key: getattr(row, key) for key in ("id", "number", "status", "request", "response",
              "error_code", "error_detail", "trace", "regression_id", "created_at")} for row in rows]


@router.get("/regressions")
def regressions(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.scalars(select(EvaluationRegression).filter_by(owner_id=user.id)).all()
    return [{"id": row.id, "error_code": row.error_code, "case_id": row.payload["case"]["id"],
             "group": row.payload["group"], "created_at": row.created_at} for row in rows]


def blind_options(run, case_id, trial):
    result = run.result or {}
    pairs = [row for row in result.get("generated", []) if row["case_id"] == case_id and row["trial"] == trial]
    if len(pairs) != 2:
        raise HTTPException(404, "找不到该组生成问句")
    return sorted(pairs, key=lambda row: fingerprint([run.id, case_id, trial, row["arm"]]))


@router.get("/runs/{run_id}/blind/{case_id}")
def blind(run_id: str, case_id: str, trial: int = 1,
          db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    run = owned_run(db, user.id, run_id)
    choices = blind_options(run, case_id, trial)
    case = next(row for row in run.plan["cases"] if row["id"] == case_id)
    return {"case_id": case_id, "diary": case["diary"], "trial": trial,
            "choices": [value["question"] for value in choices]}


@router.post("/runs/{run_id}/reviews", status_code=201)
def add_review(run_id: str, body: ReviewInput, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    run = owned_run(db, user.id, run_id)
    if run.status in ACTIVE:
        raise HTTPException(409, "请等待此轮结束后复核")
    case = next((row for row in run.plan.get("cases", []) if row["id"] == body.case_id), None)
    if case is None:
        raise HTTPException(404, "找不到该案例")
    if (body.preference is None) == (body.expected is None):
        raise HTTPException(422, "每次复核提交偏好或一组规则标签")
    review = body.model_dump() | {"previous_expected": case.get("expected"), "previous_preference": case.get("preference")}
    if body.preference:
        options = blind_options(run, body.case_id, body.trial)
        review["preferred_arm"] = {"left": options[0]["arm"], "right": options[1]["arm"]}.get(
            body.preference, body.preference)
    elif body.expected is None or not set(body.expected) <= set(RULE_NAMES) or not case["question"]:
        raise HTTPException(422, "复核需要明确的偏好或绑定问句的新标签")
    revised = None
    if body.expected is not None and body.preference is None:
        parent = owned_asset(db, user.id, run.plan["dataset"]["id"], "dataset")
        updated = [row | {"expected": body.expected} if row["id"] == body.case_id else row
                   for row in parent.payload["cases"]]
        revised = put_asset(db, user.id, "dataset", parent.title, parent.payload | {"cases": updated}, parent.id)
        review["dataset_revision_id"] = revised["id"]
    row = EvaluationReview(id=uuid4().hex, run_id=run.id, payload=review, created_at=now())
    db.add(row)
    db.commit()
    return row.payload | {"id": row.id}


@router.get("/runs/{run_id}/reviews")
def reviews(run_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    owned_run(db, user.id, run_id)
    rows = db.scalars(select(EvaluationReview).filter_by(run_id=run_id).order_by(EvaluationReview.created_at)).all()
    return [row.payload | {"id": row.id, "created_at": row.created_at} for row in rows]


@router.post("/runs/{run_id}/recompute")
def recompute(run_id: str, body: Recompute, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    from evaluations.experiments import point_metrics

    run = owned_run(db, user.id, run_id)
    dataset = owned_asset(db, user.id, body.dataset_id, "dataset")
    if run.status != "completed" or run.plan["experiment"] not in {"judge", "ablation"}:
        raise HTTPException(409, "重新比对需要已计分的评委实验")
    original = owned_asset(db, user.id, run.plan["dataset"]["id"], "dataset")
    without_labels = lambda cases: [{key: val for key, val in case.items() if key != "expected"} for case in cases]
    if without_labels(original.payload["cases"]) != without_labels(dataset.payload["cases"]):
        raise HTTPException(422, "重新比对只接受输入完全相同的标签版本")
    expected = {case["id"]: case["expected"] for case in dataset.payload["cases"]}
    rows = [task.payload | {"case": task.payload["case"] | {"expected": expected[task.payload["case"]["id"]]},
                           "result": task.result}
            for task in db.scalars(select(EvaluationTask).filter_by(run_id=run.id, stage="judge"))]
    scores, _ = point_metrics(rows)
    return {"run_id": run.id, "dataset_id": dataset.id, "scores": scores}


@router.post("/runs/{run_id}/generation-decision", status_code=201)
def generation_decision(run_id: str, body: GenerationDecision, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    run = owned_run(db, user.id, run_id)
    checked = db.scalars(select(EvaluationReview).filter_by(run_id=run.id)).all()
    if (run.status != "completed" or run.plan["experiment"] != "generation_ab" or run.plan["mode"] != "live"
            or not any(row.payload.get("preferred_arm") for row in checked)):
        raise HTTPException(422, "发布决策需要已完成的真实生成对照及作者盲审")
    row = EvaluationReview(id=uuid4().hex, run_id=run.id, created_at=now(),
                           payload=body.model_dump() | {"type": "generation_decision"})
    db.add(row)
    db.commit()
    return row.payload | {"id": row.id}


@router.get("/runs/{run_id}/report", response_class=HTMLResponse)
def report(run_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    data = detail(run_id, db, user)
    outcome = data["result"] or {}
    def cell(value):
        return f"<td>{escape(str(value))}</td>"

    def table(headers, records):
        if not records:
            return ""
        heading = "".join(f"<th>{escape(header)}</th>" for header in headers)
        body = "".join("<tr>" + "".join(cell(value) for value in record) + "</tr>" for record in records)
        return f"<table><thead><tr>{heading}</tr></thead><tbody>{body}</tbody></table>"

    metrics = table(("版本", "标注命中", "有效覆盖", "共同有效命中", "原样复评一致", "证据不足"), [
        (arm.upper(), f"{row['matched']}/{row['labeled']}", f"{row['valid']}/{row['planned']}",
         f"{row['common_valid_matched']}/{row['common_valid_labeled']}",
         f"{row['repeat_agreed']}/{row['repeat_comparable']}", row["insufficient"])
        for arm, row in outcome.get("scores", {}).items()])
    priorities = table(("案例", "规则", "预期", "A", "B", "变化"), [
        (row["case_id"], RULE_NAMES[row["rule"]], row["expected"] or "—", row["verdicts"]["a"],
         row["verdicts"]["b"], row["status"]) for row in outcome.get("pair_review", []) if row["status"] != "agreed"])
    summary = escape(json.dumps(outcome.get("usage", {}), ensure_ascii=False, indent=2))
    rows = []
    for task in data["tasks"]:
        title = escape(task["stage"] + " · " + task["status"])
        case = task["payload"].get("case", {})
        excerpt = escape(case.get("question", ""))
        diary = escape(case.get("diary", ""))
        result = escape(json.dumps(task["result"], ensure_ascii=False, indent=2))
        rows.append(f"<details><summary>{title} {excerpt}</summary><p>{diary}</p><pre>{result}</pre></details>")
    return (f"<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>MindTrace 评测</title>"
            f"<style>body{{margin:3rem auto;max-width:62rem;padding:0 1rem;font:16px system-ui;color:#24332d}}"
            f"pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f7f5;padding:1rem}}"
            f"td,th{{text-align:left;padding:.6rem;border-bottom:1px solid #d6dfd9}}"
            f"details{{margin:0.7rem 0}}</style><h1>MindTrace 评测</h1>"
            f"<p>{escape(data['experiment'])} · {escape(data['mode'])} · {escape(data['status'])} · {escape(run_id)}</p>"
            f"{metrics}{priorities}<details><summary>调用与开销</summary><pre>{summary}</pre></details>"
            f"<h2>任务记录</h2>{''.join(rows)}</html>")
