"""Validate assets and freeze a reproducible evaluation plan."""

import hashlib
import json
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ai import client
from ai.anonymize import anonymize_messages, anonymize_text
from ai.prompts.registry import fill_template
from evaluations.judge import EXAMPLES, JUDGE, PROTOCOL, RULE_IDS, RULE_NAMES, GROUPS

Outcome = Literal["pass", "fail", "insufficient_evidence"]
Partition = Literal["development_discovery", "development_selection", "independent", "calibration", "regression"]
Experiment = Literal["judge", "ablation", "autorubric", "generation_ab", "validation_regression"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Variant(Input):
    question: str = Field(min_length=1, max_length=4000)
    generation_id: str | None = None
    question_id: str | None = None
    acceptance: Literal["accepted", "rejected"] | None = None


class Case(Input):
    id: str = Field(min_length=1, max_length=200)
    group_id: str = Field(min_length=1, max_length=200)
    partition: Partition = "calibration"
    diary: str = Field(min_length=1, max_length=30000)
    question: str | None = Field(default=None, min_length=1, max_length=4000)
    expected: dict[str, Outcome] = Field(default_factory=dict)
    variants: dict[Literal["a", "b"], Variant] = Field(default_factory=dict)
    preference: Literal["a", "b", "tie", "both_bad"] | None = None
    author_comment: str = Field(default="", max_length=4000)
    source: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_case(self):
        if self.variants and set(self.variants) != {"a", "b"}:
            raise ValueError("成对输入需要同时提供 a 和 b")
        if self.preference and not self.variants:
            raise ValueError("偏好标签需要对应一对实际问句")
        if self.expected and (not self.question or not set(self.expected) <= set(RULE_IDS)):
            raise ValueError("人工预期须绑定实际问句和已登记规则")
        return self


class DatasetInput(Input):
    title: str = Field(min_length=1, max_length=180)
    origin: Literal["synthetic", "author"]
    cases: list[Case] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def valid_partitions(self):
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("案例 ID 必须唯一")
        partitions = {}
        for case in self.cases:
            if partitions.setdefault(case.group_id, case.partition) != case.partition:
                raise ValueError("同一事件组不能跨分区")
            if case.partition == "regression" and self.origin != "synthetic":
                raise ValueError("自动回归库使用合成样例")
        return self


class JudgeInput(Input):
    title: str = Field(min_length=1, max_length=180)
    parent_id: str | None = None
    rules: dict[str, str]
    examples: dict[Literal["grounding", "clarity"], str] | None = None
    candidate_run_id: str | None = None
    candidate_id: str | None = None

    @model_validator(mode="after")
    def complete_rules(self):
        if set(self.rules) != set(RULE_IDS) or any(not value.strip() or len(value) > 10000 for value in self.rules.values()):
            raise ValueError("评委版本须提供六条非空规则")
        if bool(self.candidate_run_id) != bool(self.candidate_id):
            raise ValueError("候选来源需要提供运行 ID 和候选 ID")
        return self


class RunInput(Input):
    operation_id: str = Field(min_length=1, max_length=80)
    experiment: Experiment = "judge"
    dataset_id: str | None = None
    judge_ids: list[str] = Field(default_factory=lambda: ["builtin-stepwise"], min_length=1, max_length=2)
    focus_rule: Literal["premise_grounding", "source_consistency", "ambiguous_reference", "wording_clarity",
                        "reflection_stalls", "reflection_overreach", "depth"] | None = None
    partition: Partition | None = None
    mode: Literal["dry", "live", "replay"] = "dry"
    replay_run_id: str | None = None
    live_confirmed: bool = False
    repetitions: int = Field(default=1, ge=1, le=10)
    max_provider_calls: int = Field(default=0, ge=0, le=10000)
    max_tokens: int = Field(default=2048, ge=256, le=8192)
    generation_versions: tuple[str, str] | None = None
    failure_code: str | None = None


def now():
    return datetime.now(timezone.utc).isoformat()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def asset_dict(asset):
    return {"id": asset.id, "kind": asset.kind, "title": asset.title, "parent_id": asset.parent_id,
            "fingerprint": asset.fingerprint, "payload": asset.payload, "created_at": asset.created_at}


BUILTIN = {"id": "builtin-stepwise", "kind": "judge", "title": "六条分步规则 · 初版",
           "payload": JUDGE | {"examples": EXAMPLES}, "fingerprint": fingerprint(JUDGE | {"examples": EXAMPLES})}
PROTOCOL_REVISION = "mindtrace-eval-1"


def implementation_signature():
    folder = Path(__file__).resolve().parent
    sources = [folder / name for name in ("judge.py", "plans.py", "experiments.py", "learning.py", "store.py")]
    sources.append(folder.parent / "ai" / "question_generation.py")
    return fingerprint([version("py-openjudge"), *(hashlib.sha256(path.read_bytes()).hexdigest() for path in sources)])


def mask_case(case, words):
    result = case.copy()
    for name in ("diary", "question", "author_comment"):
        if result.get(name):
            result[name] = anonymize_text(result[name], words)
    result["variants"] = {arm: value | {"question": anonymize_text(value["question"], words)}
                          for arm, value in result["variants"].items()}
    return result


def generation_messages(case, version, words):
    filled = fill_template("generate_question", {
        "recordContent": case["diary"], "userProfile": "", "recentContext": "", "toneInstruction": "",
    }, version)
    if filled is None:
        raise ValueError(f"找不到生成 Prompt 版本 {version}")
    return anonymize_messages(filled.messages, words)


def build_plan(request, dataset, judges, words):
    plan = request.model_dump(mode="json")
    plan["revision"] = PROTOCOL_REVISION
    plan["implementation"] = implementation_signature()
    plan["model"] = client.AI_MODEL
    plan["judges"] = judges
    plan["dataset"] = {key: dataset[key] for key in ("id", "title", "fingerprint")}
    plan["origin"] = dataset["payload"]["origin"]
    cases = [mask_case(case, words) if request.mode != "replay" else case
             for case in dataset["payload"]["cases"] if not request.partition or case["partition"] == request.partition]
    if not cases:
        raise ValueError("当前数据分区没有案例")
    if request.experiment == "ablation":
        if len(judges) != 2 or not request.focus_rule:
            raise ValueError("消融需要两个评委版本和一个变更目标")
        old, new = (judge["payload"] for judge in judges)
        target = GROUPS["clarity"][-2:] if request.focus_rule == "depth" else (request.focus_rule,)
        changed = {key for key in RULE_IDS if old["rules"][key] != new["rules"][key]}
        if changed != set(target) or any(old[k] != new[k] for k in ("examples", "protocol", "prompt_version")):
            raise ValueError("两版只能修改指定规则文本。共享深度路径一次修改两条关联规则")
        plan["rules"] = list(target)
    else:
        if len(judges) != 1:
            raise ValueError("此实验只使用一套固定评委")
        plan["rules"] = list(RULE_IDS)
    if request.experiment in {"judge", "ablation"} and any(not case["question"] for case in cases):
        raise ValueError("评委实验需要实际问句")
    if request.experiment == "generation_ab":
        if request.generation_versions:
            if len(set(request.generation_versions)) != 2:
                raise ValueError("生成对照需要两个不同的 Prompt 版本")
            for case in cases:
                case["generation_prompts"] = {arm: generation_messages(case, version, words)
                                              for arm, version in zip(("a", "b"), request.generation_versions)}
        elif any(not case["variants"] for case in cases):
            raise ValueError("生成对照需要两版实际问句或两个生成 Prompt 版本")
    if request.experiment == "autorubric":
        plan["cases"] = [case for case in cases if case["partition"] in
                         {"development_discovery", "development_selection", "independent"} and case["variants"]]
        discovery = [case for case in plan["cases"] if case["partition"] == "development_discovery"
                     and case["preference"] in {"a", "b"}]
        holdout = [case for case in plan["cases"] if case["partition"] == "development_selection"
                   and case["preference"] in {"a", "b"}]
        if not discovery or not holdout:
            raise ValueError("归纳对照需要发现侧和留出侧都有明确的成对偏好")
    else:
        plan["cases"] = cases
    return plan
