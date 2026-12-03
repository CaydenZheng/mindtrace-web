"""Durable evaluation worker. Start with python -m evaluations.worker."""

import asyncio
import logging

from loguru import logger as upstream_logger

from database import SessionLocal
from evaluations.experiments import evaluate_questions, run_regression
from evaluations.learning import learn
from evaluations.plans import implementation_signature
from evaluations.store import RunStopped, claim

logger = logging.getLogger(__name__)
upstream_logger.disable("openjudge")


async def run_next(factory=SessionLocal):
    store = claim(factory)
    if store is None:
        return False
    try:
        if store.plan["implementation"] != implementation_signature():
            raise RunStopped("implementation_changed")
        if store.plan["experiment"] == "autorubric":
            result = await learn(store)
        elif store.plan["experiment"] == "validation_regression":
            result = await run_regression(store)
        else:
            result = await evaluate_questions(store)
        result["usage"] = store.usage()
        store.finish("completed" if result.get("gate_open", True) else "blocked", result=result)
    except RunStopped as error:
        store.finish("cancelled" if error.reason == "cancelled" else "blocked", error=error.reason,
                     result={"usage": store.usage()})
    except Exception as error:
        logger.error("Evaluation run %s failed (%s)", store.run_id, type(error).__name__)
        store.finish("failed", error=type(error).__name__)
    return True


async def serve():
    from sqlalchemy import inspect
    from database import engine

    while not inspect(engine).has_table("evaluation_runs"):
        await asyncio.sleep(2)
    while True:
        if not await run_next():
            await asyncio.sleep(1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve())
