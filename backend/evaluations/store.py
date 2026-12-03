"""Persist claims and every model attempt before dispatching the next step."""

import time
from datetime import datetime
from uuid import uuid4

from sqlalchemy import and_, case, delete, func, or_, select, update
from sqlalchemy.dialects.sqlite import insert

from ai import client
from ai.tracing import evaluation_labels, trace_scope
from evaluations.judge import InvalidObservation
from evaluations.plans import fingerprint, now
from models.evaluation import (
    EvaluationAsset, EvaluationAttempt, EvaluationRegression, EvaluationReview, EvaluationRun, EvaluationTask,
)

LEASE_SECONDS = 300
MAX_VALIDATION_RETRIES = 3
ACTIVE = {"queued", "running"}
FINISHED = {"completed", "blocked", "cancelled", "failed"}


class RunStopped(RuntimeError):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def delete_owner_data(db, owner):
    """Participate in the account-deletion transaction."""
    runs = select(EvaluationRun.id).where(EvaluationRun.owner_id == owner)
    tasks = select(EvaluationTask.id).where(EvaluationTask.run_id.in_(runs))
    db.execute(delete(EvaluationAttempt).where(EvaluationAttempt.task_id.in_(tasks)))
    db.execute(delete(EvaluationReview).where(EvaluationReview.run_id.in_(runs)))
    db.execute(delete(EvaluationTask).where(EvaluationTask.run_id.in_(runs)))
    db.execute(delete(EvaluationRun).where(EvaluationRun.owner_id == owner))
    db.execute(delete(EvaluationRegression).where(EvaluationRegression.owner_id == owner))
    db.execute(delete(EvaluationAsset).where(EvaluationAsset.owner_id == owner))


def claim(factory):
    current = int(time.time())
    token = uuid4().hex
    available = or_(EvaluationRun.status == "queued",
                    and_(EvaluationRun.status == "running", EvaluationRun.lease_until < current))
    with factory.begin() as db:
        target = select(EvaluationRun.id).where(available).order_by(EvaluationRun.created_at).limit(1).scalar_subquery()
        row = db.execute(update(EvaluationRun).where(EvaluationRun.id == target, available).values(
            status="running", worker_token=token, lease_until=current + LEASE_SECONDS, updated_at=now()
        ).returning(EvaluationRun.id, EvaluationRun.plan, EvaluationRun.owner_id)).first()
        if row is None:
            return None
        run_id, plan, owner = row
        tasks = select(EvaluationTask.id).where(EvaluationTask.run_id == run_id)
        stale = db.execute(update(EvaluationAttempt).where(EvaluationAttempt.task_id.in_(tasks),
                           EvaluationAttempt.status == "dispatching").values(
                               status="unknown", error_code="execution.interrupted"
                           ).returning(EvaluationAttempt.task_id)).scalars().all()
        if stale:
            db.execute(update(EvaluationTask).where(EvaluationTask.id.in_(stale)).values(
                status="failed", result={"error": "execution.interrupted"}))
    return Store(factory, run_id, plan, owner, token)


class Store:
    def __init__(self, factory, run_id, plan, owner, token):
        self.factory, self.run_id, self.plan, self.owner, self.token = factory, run_id, plan, owner, token

    def guard(self, db, *, dispatch=False):
        where = [EvaluationRun.id == self.run_id, EvaluationRun.worker_token == self.token,
                 EvaluationRun.status == "running", EvaluationRun.cancel_requested.is_(False)]
        live = dispatch and self.plan["mode"] == "live"
        if live:
            where.append(EvaluationRun.provider_calls < self.plan["max_provider_calls"])
        values = {"lease_until": int(time.time()) + LEASE_SECONDS, "updated_at": now()}
        if live:
            values["provider_calls"] = EvaluationRun.provider_calls + 1
        if not db.execute(update(EvaluationRun).where(*where).values(**values)).rowcount:
            run = db.get(EvaluationRun, self.run_id)
            if run is None or run.worker_token != self.token:
                raise RunStopped("lease_lost")
            raise RunStopped("cancelled" if run.cancel_requested else "budget_exhausted")

    def finish(self, status, *, result=None, error=None):
        with self.factory.begin() as db:
            if status == "completed" and result and result.get("candidates"):
                self.guard(db)
                for candidate in result["candidates"]:
                    ident = fingerprint([self.run_id, candidate["id"]])
                    candidate["asset_id"] = ident
                    db.execute(insert(EvaluationAsset).values(
                        id=ident, owner_id=self.owner, kind="candidate", title=candidate["card"]["criterion"],
                        fingerprint=candidate["id"], payload=candidate | {"status": "candidate", "run_id": self.run_id},
                        created_at=now()).on_conflict_do_nothing())
            db.execute(update(EvaluationRun).where(
                EvaluationRun.id == self.run_id, EvaluationRun.worker_token == self.token
            ).values(status=case((EvaluationRun.cancel_requested.is_(True), "cancelled"), else_=status),
                     result=result, error=error, worker_token=None, lease_until=None, updated_at=now()))

    def prepare_task(self, key, stage, payload):
        with self.factory.begin() as db:
            self.guard(db)
            row = db.scalar(select(EvaluationTask).filter_by(run_id=self.run_id, task_key=key))
            if row is None:
                row = EvaluationTask(id=uuid4().hex, run_id=self.run_id, task_key=key,
                                     stage=stage, status="waiting", payload=payload)
                db.add(row)
            elif row.stage != stage or row.payload != payload:
                raise ValueError("Frozen task input changed")
            return row.id, row.status, row.result

    def checkpoint(self, key, stage, payload, result):
        task_id, status, cached = self.prepare_task(key, stage, payload)
        if status == "valid":
            return cached
        with self.factory.begin() as db:
            self.guard(db)
            row = db.get(EvaluationTask, task_id)
            row.status, row.result = "valid", result
        return result

    def read_source(self, run_id, key, number):
        if not run_id:
            return None
        with self.factory() as db:
            return db.execute(select(EvaluationTask, EvaluationAttempt)
                              .join(EvaluationRun, EvaluationRun.id == EvaluationTask.run_id)
                              .join(EvaluationAttempt, EvaluationAttempt.task_id == EvaluationTask.id)
                              .where(EvaluationRun.owner_id == self.owner, EvaluationRun.id == run_id,
                                     EvaluationTask.task_key == key, EvaluationAttempt.number == number)).first()

    def start_attempt(self, task_id, request, *, reuse=False):
        with self.factory.begin() as db:
            self.guard(db, dispatch=not reuse)
            number = db.scalar(select(func.coalesce(func.max(EvaluationAttempt.number), 0))
                               .where(EvaluationAttempt.task_id == task_id)) + 1
            row = EvaluationAttempt(id=uuid4().hex, task_id=task_id, number=number, status="dispatching",
                                    request=request, created_at=now())
            db.add(row)
            return row.id

    def record_attempt(self, attempt_id, raw, trace, result, error, stage, payload, *, terminal):
        with self.factory.begin() as db:
            # An in-flight response still belongs in the ledger after cancellation.
            if not db.execute(update(EvaluationRun).where(EvaluationRun.id == self.run_id,
                    EvaluationRun.worker_token == self.token).values(updated_at=now())).rowcount:
                raise RunStopped("lease_lost")
            attempt = db.get(EvaluationAttempt, attempt_id)
            task = db.get(EvaluationTask, attempt.task_id)
            attempt.response, attempt.trace = raw, trace
            attempt.status = "valid" if error is None else "invalid"
            if error is not None:
                attempt.error_code, attempt.error_detail = error.code, str(error)
                if stage == "judge" and self.plan["origin"] == "synthetic" and "." in error.code:
                    task_case = payload["case"]
                    regression = {"case": {key: task_case[key] for key in
                                           ("id", "group_id", "diary", "question", "expected")},
                                  "judge": payload["judge"], "group": payload["group"],
                                  "rules": payload["rules"], "protocol": self.plan["revision"],
                                  "grounding": payload.get("grounding")}
                    version = [task_case[key] for key in ("id", "diary", "question")]
                    regression_id = fingerprint([self.owner, version, regression["judge"]["fingerprint"],
                                                 regression["group"], regression["rules"], regression["protocol"], error.code])
                    db.execute(insert(EvaluationRegression).values(
                        id=regression_id, owner_id=self.owner, error_code=error.code,
                        payload=regression, created_at=now()).on_conflict_do_nothing())
                    attempt.regression_id = regression_id
            task.status = "valid" if error is None else ("failed" if terminal else "waiting")
            task.result = result if error is None else {"error": error.code, "detail": str(error)}

    async def perform(self, key, stage, payload, messages, decode, dry_response, *, retries=0, allow_empty=False):
        task_id, status, result = self.prepare_task(key, stage, payload)
        if status in {"valid", "failed"}:
            return result
        request = {"messages": messages, "model": self.plan["model"], "max_tokens": self.plan["max_tokens"],
                   "json_object": True, "disable_thinking": True}
        with self.factory() as db:
            prior = db.scalars(select(EvaluationAttempt.number).where(EvaluationAttempt.task_id == task_id)).all()
        for number in range(len(prior) + 1, retries + 2):
            raw, trace = None, None
            replay = self.plan["mode"] == "replay"
            source_id = self.plan.get("replay_run_id") if replay else self.plan.get("reuse_run_id")
            source = self.read_source(source_id, key, number) if replay else self.reusable(source_id, key, request)
            if replay and (source is None or source[1].request != request or source[1].status == "unknown"):
                raise RunStopped("replay_request_mismatch")
            attempt_id = self.start_attempt(task_id, request, reuse=source is not None)
            error = None
            with evaluation_labels(run_id=self.run_id, task_id=task_id, attempt_id=attempt_id):
                with trace_scope("evaluation_attempt", capture_mode="metadata", in_memory=True) as observation:
                    if source:
                        raw = source[1].response
                        observation.document["source_attempt_id"] = source[1].id
                    elif self.plan["mode"] == "dry":
                        raw = dry_response()
                    else:
                        raw, _ = await client.call_ai_with_retry(messages, max_tokens=request["max_tokens"],
                            json_object=True, disable_thinking=True, model=request["model"], max_retries=0)
                    try:
                        if raw is None and not allow_empty:
                            raise InvalidObservation("execution.empty_response", "未取得模型输出")
                        result = decode(raw)
                    except InvalidObservation as caught:
                        error = caught
                        result = {"error": caught.code, "detail": str(caught)}
                trace = observation.document
            self.record_attempt(attempt_id, raw, trace, result, error, stage, payload, terminal=number == retries + 1)
            if error is None:
                break
        return result

    def reusable(self, run_id, key, request):
        if not run_id:
            return None
        with self.factory() as db:
            rows = db.execute(select(EvaluationTask, EvaluationAttempt)
                              .join(EvaluationRun, EvaluationRun.id == EvaluationTask.run_id)
                              .join(EvaluationAttempt, EvaluationAttempt.task_id == EvaluationTask.id)
                              .where(EvaluationRun.owner_id == self.owner, EvaluationRun.id == run_id,
                                     EvaluationTask.task_key == key, EvaluationAttempt.status == "valid")
                              .order_by(EvaluationAttempt.number.desc())).all()
            return next((row for row in rows if row[1].request == request), None)

    def usage(self):
        with self.factory() as db:
            run = db.get(EvaluationRun, self.run_id)
            rows = db.execute(select(EvaluationTask.stage, EvaluationAttempt)
                              .join(EvaluationAttempt, EvaluationAttempt.task_id == EvaluationTask.id)
                              .where(EvaluationTask.run_id == self.run_id)).all()
        traces = [row.trace for _, row in rows if row.trace]
        summaries = [trace["usage_summary"] for trace in traces]
        elapsed = (max(datetime.fromisoformat(t["finished_at"]) for t in traces)
                   - min(datetime.fromisoformat(t["started_at"]) for t in traces)).total_seconds() if traces else 0
        return {"mode": self.plan["mode"], "provider_calls": run.provider_calls, "attempts": len(rows),
                "retries": sum(row.number > 1 for _, row in rows),
                "first_attempt_valid": sum(row.number == 1 and row.status == "valid" for stage, row in rows if stage == "judge"),
                "first_attempt_count": sum(row.number == 1 for stage, row in rows if stage == "judge"),
                "known_total_tokens": sum(s["known_total_tokens"] for s in summaries),
                "unknown_usage_calls": max(0, run.provider_calls - sum(s["usage_known_attempts"] for s in summaries)),
                "elapsed_ms": round(elapsed * 1000, 2),
                "summed_attempt_ms": round(sum(t["elapsed_ms"] for t in traces), 2)}
