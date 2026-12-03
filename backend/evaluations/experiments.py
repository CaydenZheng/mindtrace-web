"""Run project evaluation stages through OpenJudge and persist their observations."""

import json
from collections import Counter, defaultdict
from importlib.metadata import version
from random import Random

from openjudge.graders.base_grader import BaseGrader
from openjudge.graders.schema import GraderMode, GraderResult
from openjudge.runner.grading_runner import GraderConfig, GradingRunner

from ai.output import QuestionsOutput, validate_output
from ai.harness import FALLBACK_QUESTIONS
from ai.question_generation import select_questions
from evaluations.judge import GROUPS, Verdict, assess, messages, offline_fixture, worst
from evaluations.plans import fingerprint
from evaluations.store import MAX_VALIDATION_RETRIES, RunStopped


class DiaryGrader(BaseGrader):
    def __init__(self, store):
        super().__init__(name="diary", mode=GraderMode.POINTWISE)
        self.store = store

    def __deepcopy__(self, memo):
        return self

    async def _aevaluate(self, *, item):
        group, case, profile = item["group"], item["case"], item["judge"]["payload"]
        try:
            result = await self.store.perform(item["key"], "judge", item, messages(profile, group, case, item.get("grounding")),
                lambda raw: assess(group, case, raw, item.get("grounding")), lambda: offline_fixture(group, case),
                retries=MAX_VALIDATION_RETRIES)
        except RunStopped as error:
            result = {"error": error.reason}
        return GraderResult(name=self.name, metadata=result)


async def judge_batch(store, items):
    if not items:
        return []
    runner = GradingRunner({"diary": GraderConfig(grader=DiaryGrader(store), mapper={"item": "item"})},
                           max_concurrency=4, show_progress=False)
    results = (await runner.arun([{"item": item} for item in items]))["diary"]
    return [item | {"result": result.metadata or {"error": "execution.grader_error"}}
            for item, result in zip(items, results)]


async def generate(store, case, arm, trial):
    messages = case["generation_prompts"][arm]
    key = fingerprint(["generate", case["id"], arm, trial])
    payload = {"case_id": case["id"], "arm": arm, "template_version":
               store.plan["generation_versions"][("a", "b").index(arm)]}

    def decode(raw):
        questions, evaluation, accepted = select_questions(
            raw, case["diary"], [], fallback_factory=lambda: Random(key).choice(FALLBACK_QUESTIONS).model_dump())
        # Freeze the first selection, including fallback, in the generation task.
        return {"question": questions[0]["text"], "questions": questions, "accepted": accepted,
                "generation_id": key, "harness": evaluation.details.to_dict(),
                "parsed": validate_output(raw, QuestionsOutput)}

    result = await store.perform(key, "generate", payload, messages, decode,
        lambda: json.dumps({"main_question": {"text": "经历这件事后，哪一个选择让你想重新考虑？"}}),
        allow_empty=True)
    return result


def judge_item(case, judge, arm, trial, group, rules, grounding=None):
    return {"key": fingerprint([case["id"], arm, trial, group]), "case": case,
            "judge": judge, "arm": arm, "trial": trial, "rules": rules, "group": group,
            "grounding": grounding}


def point_metrics(rows):
    arms = defaultdict(list)
    repetitions = defaultdict(list)
    paired = defaultdict(dict)
    cases = {}
    for row in rows:
        case, result = row["case"], row["result"]
        for rule in row["rules"]:
            status = result.get("labels", {}).get(rule, Verdict.INVALID)
            key = (case["id"], row["trial"], rule)
            gold = case["expected"].get(rule)
            cases.setdefault((case["id"], row["arm"], row["trial"]), {})[rule] = status
            arms[row["arm"]].append((status, gold))
            paired[key][row["arm"]] = (status, gold)
            repetitions[(case["id"], row["arm"], rule)].append(status)

    summary = {}
    for arm, pairs in arms.items():
        repeat_groups = [values for (_, ident, _), values in repetitions.items() if ident == arm and len(values) > 1]
        comparable = [values for values in repeat_groups if all(value != Verdict.INVALID for value in values)]
        common = [pair[arm] for pair in paired.values() if len(pair) == 2
                  and all(status != Verdict.INVALID for status, gold in pair.values()) and pair[arm][1] is not None]
        summary[arm] = {
            "planned": len(pairs), "labeled": sum(gold is not None for _, gold in pairs),
            "matched": sum(status == gold for status, gold in pairs),
            "valid": sum(status != Verdict.INVALID for status, _ in pairs),
            "insufficient": sum(status == Verdict.INSUFFICIENT for status, _ in pairs),
            "common_valid_labeled": len(common), "common_valid_matched": sum(status == gold for status, gold in common),
            "repeat_planned": len(repeat_groups), "repeat_comparable": len(comparable),
            "repeat_agreed": sum(len(set(values)) == 1 for values in comparable),
        }
    return summary, [{"case_id": cid, "arm": arm, "trial": trial, "labels": labels,
                      "verdict": worst(list(labels.values()))} for (cid, arm, trial), labels in cases.items()]


def pair_review(rows):
    """Compare the two arms by case, repetition and rule using the same labels."""
    paired = defaultdict(dict)
    for row in rows:
        for rule in row["rules"]:
            paired[(row["case"]["id"], row["trial"], rule)][row["arm"]] = row
    output = []
    for (case_id, trial, rule), arms in paired.items():
        if set(arms) != {"a", "b"}:
            continue
        votes = {arm: row["result"].get("labels", {}).get(rule, Verdict.INVALID) for arm, row in arms.items()}
        expected = arms["a"]["case"]["expected"].get(rule)
        if Verdict.INVALID in votes.values():
            status = "invalid"
        elif expected and votes["a"] == expected and votes["b"] != expected:
            status = "regression"
        elif expected and votes["a"] != expected and votes["b"] == expected:
            status = "improved"
        elif expected and votes["a"] != expected and votes["b"] != expected:
            status = "both_missed"
        else:
            status = "changed" if votes["a"] != votes["b"] else "agreed"
        output.append({"case_id": case_id, "trial": trial, "rule": rule,
                       "verdicts": votes, "expected": expected, "status": status})
    return output


async def evaluate_questions(store):
    plan = store.plan
    cases, generated, failed_generations = [], [], []
    for idx, original in enumerate(plan["cases"]):
        for trial in range(1, plan["repetitions"] + 1):
            arms = ("a", "b") if (idx + trial) % 2 else ("b", "a")
            if plan["experiment"] == "generation_ab":
                for arm in arms:
                    result = (await generate(store, original, arm, trial) if original.get("generation_prompts")
                              else original["variants"][arm])
                    if "question" not in result:
                        failed_generations.append({"case_id": original["id"], "arm": arm, "trial": trial} | result)
                        continue
                    # The pinned labels refer to historical question IDs. New generations need a new review.
                    generated.append({"case_id": original["id"], "arm": arm, "trial": trial} | result)
                    case = {key: original[key] for key in ("id", "group_id", "diary")}
                    cases.append((case | {"question": result["question"], "expected": {}}, plan["judges"][0], arm, trial))
            else:
                cases.extend(({key: original[key] for key in ("id", "group_id", "diary", "question", "expected")},
                              plan["judges"][("a", "b").index(arm)], arm, trial)
                             for arm in (arms if plan["experiment"] == "ablation" else ("a",)))
    ground = [judge_item(case, judge, arm, trial, "grounding",
                         [key for key in GROUPS["grounding"] if key in plan["rules"]])
              for case, judge, arm, trial in cases if set(GROUPS["grounding"]) & set(plan["rules"])]
    grounded = await judge_batch(store, ground)
    by_case = {(row["case"]["id"], row["arm"], row["trial"]): row["result"] for row in grounded}
    clarity = [judge_item(case, judge, arm, trial, "clarity",
                          [key for key in GROUPS["clarity"] if key in plan["rules"]],
                          by_case.get((case["id"], arm, trial))) for case, judge, arm, trial in cases
               if set(GROUPS["clarity"]) & set(plan["rules"])]
    rows = grounded + await judge_batch(store, clarity)
    ready = bool(rows) and not failed_generations and all("labels" in row["result"] for row in rows)
    scores, questions = point_metrics(rows) if ready else ({}, [])
    preferences = []
    if plan["experiment"] == "generation_ab" and not plan["generation_versions"]:
        preferences = [{"case_id": case["id"], "preference": case["preference"],
                        "acceptance": {arm: variant.get("acceptance") for arm, variant in case["variants"].items()}}
                       for case in plan["cases"]]
    return {"gate_open": ready, "scores": scores, "questions": questions, "generated": generated,
            "pair_review": pair_review(rows),
            "blocked_reasons": dict(Counter(row["result"]["error"] for row in rows if "error" in row["result"])),
            "generation_errors": failed_generations, "historical_feedback": preferences,
            "groups_valid": sum("labels" in row["result"] for row in rows), "groups_planned": len(rows),
            "openjudge_version": version("py-openjudge")}


async def run_regression(store):
    items = [judge_item(task["case"], task["judge"], f"regression-{i}", 1, task["group"], task["rules"],
                       task.get("grounding")) for i, task in enumerate(store.plan["regressions"])]
    rows = await judge_batch(store, items)
    return {"gate_open": all("labels" in row["result"] for row in rows),
            "groups_valid": sum("labels" in row["result"] for row in rows), "groups_planned": len(rows),
            "scores": {}, "validation_only": True}
