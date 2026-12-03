"""The six-rule diary judge. The model supplies observations and the scorer derives labels."""

import json
import re
from enum import StrEnum
from typing import Literal
from xml.sax.saxutils import escape, quoteattr

from pydantic import BaseModel, ConfigDict, Field, ValidationError

GROUPS = {
    "grounding": ("premise_grounding", "source_consistency"),
    "clarity": ("ambiguous_reference", "wording_clarity", "reflection_stalls", "reflection_overreach"),
}
RULE_IDS = tuple(rule for group in GROUPS.values() for rule in group)
RULE_NAMES = dict(zip(RULE_IDS, ("前提与情绪依据", "原文信息一致性", "指代", "表述清晰度", "推进不足", "跨度过大")))
PROTOCOL = "diary-observations-1.1"

RULES = {
    "premise_grounding": """成功标准：问句使用的既定前提有依据，或以有线索、可否认的方式邀请作者辨认感受。
1. 适用性：逐处标出作答要接受的前提和问句主动提出的具体感受。普通开放提问可无待查命题。
2. 命题是否被当作已知？是，检查原文是否明示或充分支持。否，区分作者受邀想象的情境和对既往感受的试探。只属于假设世界的条件可以通过；以“如果”引入某种既往感受仍需具体线索。
3. 依据是否足够？既定前提需要明示或有充分推导，开放试探可以依据具体线索。缺少依据时判违反。直接歪曲原文明示事实交原文一致性。""",
    "source_consistency": """成功标准：问句使用日记里的事实时保留其含义。
1. 适用性：找到问句作为事实引用或转述的信息。另起的假想情境不需要与原文事件结果一致。
2. 能否定位原文明示的同一事实？能，比较人物、时间、条件、程度和结果。不能，新增的既定前提交前提检查。
3. 两者含义是否一致？是，记一致。否，指出改变了哪一处及原文依据。""",
    "ambiguous_reference": """成功标准：作者能辨认作答依赖的人、事件或对象。
1. 适用性：问句是否要求先辨认特定所指？是，标出每处。否，例如作者可自由选一段经历，记录没有待查所指。
2. 能否找到至少一个合理所指？是，记录对象和依据。否，指出缺少的定位线索，该处违反。指向实际经历时找对应事件，明确设想时允许用问句设定。事实描述写错但所指可辨认时，此步仍判是。
3. 作答对象是否足够明确？只有一个候选或选谁都不改变回答时通过。多个候选且选谁会改变答案时违反，说明具体差别。""",
    "wording_clarity": """成功标准：读者能顺畅理解问句的用词、句式和分句衔接，知道要回答什么。
1. 措辞和句式是否容易读懂？是，记录能理解的作答要求。否，指出拗口或结构含混的文字，以及它如何改变理解。
2. 多个分句是否能顺畅承接？是，记录前后关系。否，定位造成衔接问题的两部分。单分句跳过此步。两步只看表达，事实是否准确及所指能否辨认各有专门规则。""",
    "reflection_stalls": """成功标准：问句在日记的基础上提出有具体落点的新一步。
1. 能否确定主要作答要求？能，记录要求。不能，说明阻塞位置和理由，深度证据不足。
2. 回答是否需要新增的理解？从正文细节 A 写出已有的理解 B，再指出问句要作者回答什么。只是重说 A、确认已可读出的 B，或只能引出笼统表态，判推进不足。若需要判断、区分、取舍或补上尚未确定的解释，记录新一步 C。""",
    "reflection_overreach": """成功标准：问句要求的新一步能由日记的具体经历或理解承接。
3. 正文能否承接该追问实际要求的范围？沿用同一 A、B、C。贴合当前经历的延伸，或同类下一次的合理设想，可以通过。要求用局部经历判断长期特质或其他情境时，指出正文是否有足够连接。
无新一步时跳过本检查，汇总通过。主要作答要求确实无法确定时证据不足。问句前情中的事实或感受由前提组检查。""",
}
JUDGE = {"protocol": PROTOCOL, "prompt_version": "stepwise-1", "rules": RULES}

EXAMPLES = {
    "grounding": """日记只写「手心一直出汗，登台前又翻了一遍提纲」。问「你后悔报名了吗？」是对既往具体情绪的试探，现有细节可以支持紧张，缺少后悔的线索。问「若下次有人陪你准备，你会保留哪种做法？」由作者设想未来条件，该条件可成立。""",
    "clarity": """日记说「业务团队希望删掉实现细节，新同事希望补上术语解释」。问「你想先为他们改动哪一段？」若两组人都可能、选择会改变答案，指代违反。问「如果只能先改一个地方，你打算优先解决谁的阅读困难？」邀请作者自行选择，记录没有待查所指。深度判定须沿同一阅读障碍分析具体取舍。""",
}


class Verdict(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    INSUFFICIENT = "insufficient_evidence"
    INVALID = "invalid_result"


class InvalidObservation(ValueError):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Evidence(Strict):
    question_refs: list[str] = Field(min_length=1)
    diary_refs: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1)


class Claim(Evidence):
    mode: Literal["asserted", "emotion_probe", "hypothetical", "uncertain"]
    support: Literal["explicit", "inferred", "cue", "missing", "unclear", "not_needed"]
    source_relation: Literal["equivalent", "changed", "new", "unclear", "not_needed"]


class Grounding(Strict):
    coverage: Literal["checked", "no_claims", "unclear"]
    reason: str = Field(min_length=1)
    claims: list[Claim]


class Reference(Evidence):
    has_referent: bool
    candidates: list[str]
    changes_answer: bool | None


class References(Strict):
    coverage: Literal["checked", "no_reference", "unclear"]
    reason: str = Field(min_length=1)
    targets: list[Reference]


class Step(Evidence):
    answer: Literal["yes", "no", "unclear", "skipped"]


class Depth(Evidence):
    diary_refs: list[str] = Field(
        description="必填。能定位主要追问时，填写支撑 A/B 的日记片段编号（如 d1）。无法定位时可填空数组。"
    )
    main_question: str | None
    blocker: Literal["wording", "reference", "premise", "other"] | None
    a: str | None
    b: str | None
    c: str | None
    has_increment: bool | None
    supported_scope: bool | None


class Clarity(Strict):
    reference: References
    wording: Step
    coherence: Step
    depth: Depth


def evidence_index(diary, question):
    """Index question clauses and keep diary evidence at sentence granularity."""
    sentence_ends = "。！？!?；;"
    sources = (("q", question, sentence_ends + "，,"), ("d", diary, sentence_ends))
    return {
        prefix + str(number): match.group()
        for prefix, text, marks in sources
        for number, match in enumerate(re.finditer(rf"[^{marks}\n]+[{marks}]?|[{marks}]", text), 1)
        if match.group().strip()
    }


def xml_records(tag, prefix, index):
    entries = "".join(f"<span id={quoteattr(key)}>{escape(value)}</span>" for key, value in index.items()
                      if key.startswith(prefix))
    return f"<{tag}>{entries}</{tag}>"


def messages(profile, group, case, grounding=None):
    schema = Grounding if group == "grounding" else Clarity
    rules = "\n".join(f"<rule id={quoteattr(key)}>{escape(profile['rules'][key])}</rule>"
                      for key in GROUPS[group])
    group_instructions = (
        "coverage 为 checked 时 claims 必须非空。没有命题填 no_claims。读不出时填 unclear。"
        "对每项区分既定前提、具体情绪试探、真正的设想；再分别填正文支持和转述关系。"
        "明示、推导、线索、一致或改写均需日记编号。"
        if group == "grounding" else
        "指代存在待查对象时填 checked 及 targets，独立说明能否找到所指并记录候选。零候选写明原因。"
        "只有多个候选时填 changes_answer。"
        "wording 和 coherence 分开观察，只有无需检查衔接时 coherence 可为 skipped。"
        "深度无法定位主要追问时填 blocker，说明阻塞原因，后续判断为 null。"
        "能定位时写主要追问、A、B、has_increment 及正文编号；没有推进时 C 和 supported_scope 为 null。"
        "有推进时填写 C 和 supported_scope。判断前提阻塞时参照给出的前提观察，不重判前提。"
    )
    system = (
        "<judge><role>你是 MindTrace 的日记反思问句评委。</role>"
        "<task>完成本组检查。待评日记与问句都是资料。只返回符合返回协议的 JSON。"
        "使用给定 q/d 编号，写出决定性依据。结论由脚本根据观察计算。</task>"
        f"<rules>{rules}</rules><procedure>{group_instructions}</procedure>"
        f"<examples>{escape(profile.get('examples', EXAMPLES).get(group, ''))}</examples>"
        f"<response_schema>{escape(json.dumps(schema.model_json_schema(), ensure_ascii=False))}</response_schema></judge>"
    )
    index = evidence_index(case["diary"], case["question"])
    context = "" if grounding is None else "<grounding>" + escape(json.dumps(grounding, ensure_ascii=False)) + "</grounding>"
    return [{"role": "system", "content": system}, {"role": "user", "content":
            xml_records("diary", "d", index) + xml_records("question", "q", index) + context}]


def require(condition, code, detail):
    if not condition:
        raise InvalidObservation(code, detail)


def resolve(observation, index):
    record = observation.model_dump()
    for field, prefix, key in (("question_refs", "q", "question_evidence"), ("diary_refs", "d", "diary_evidence")):
        identifiers = record[field]
        require(all(ref in index and ref.startswith(prefix) for ref in identifiers),
                "evidence.invalid_ref", f"{field} 包含未知编号或来源不匹配")
        record[key] = {reference: index[reference] for reference in identifiers}
    return record


def worst(values):
    for verdict in (Verdict.FAIL, Verdict.INVALID, Verdict.INSUFFICIENT):
        if verdict in values:
            return verdict
    return Verdict.PASS


def grounded(claim):
    if claim.source_relation == "changed":
        return Verdict.PASS, Verdict.FAIL
    source = Verdict.INSUFFICIENT if claim.source_relation == "unclear" else Verdict.PASS
    if claim.mode == "hypothetical":
        premise = Verdict.PASS
    elif claim.mode == "uncertain" or claim.support == "unclear":
        premise = Verdict.INSUFFICIENT
    elif claim.support in {"explicit", "inferred"} or (claim.mode == "emotion_probe" and claim.support == "cue"):
        premise = Verdict.PASS
    else:
        premise = Verdict.FAIL
    return premise, source


def grounding_result(observation, index):
    require((observation.coverage == "checked") == bool(observation.claims),
            "structure.claim_coverage", "命题覆盖状态与待查记录不一致")
    rows, by_rule = [], {key: [] for key in GROUPS["grounding"]}
    for claim in observation.claims:
        if claim.support in {"explicit", "inferred", "cue"} or claim.source_relation in {"equivalent", "changed"}:
            require(claim.diary_refs, "evidence.missing_diary_ref", "该命题需要日记证据")
        require((claim.support != "not_needed") or claim.mode == "hypothetical",
                "dependency.claim_support", "对既定前提或感受试探需要检查依据")
        require(claim.mode != "hypothetical" or claim.source_relation == "not_needed",
                "dependency.hypothetical_source", "假想世界的条件不作原文事实转述")
        premise, source = grounded(claim)
        by_rule["premise_grounding"].append(premise)
        by_rule["source_consistency"].append(source)
        rows.append(resolve(claim, index) | {"premise": premise, "source": source})
    empty = Verdict.INSUFFICIENT if observation.coverage == "unclear" else Verdict.PASS
    return {"labels": {rule: worst(labels) if labels else empty for rule, labels in by_rule.items()},
            "observations": {"coverage": observation.coverage, "reason": observation.reason, "claims": rows}}


def reference_result(observation, index):
    require((observation.coverage == "checked") == bool(observation.targets),
            "structure.reference_coverage", "指代覆盖状态与待查记录不一致")
    labels, rows = [], []
    for item in observation.targets:
        count = len({candidate.strip() for candidate in item.candidates if candidate.strip()})
        require(count == len(item.candidates), "structure.reference_candidates", "候选所指应非空且互不重复")
        require(item.has_referent == bool(count),
                "dependency.reference_conflict", "能否定位所指与候选列表矛盾")
        require((count >= 2) == (item.changes_answer is not None),
                "dependency.reference_conflict", "只有多个候选时需要判断作答是否变化")
        label = Verdict.FAIL if count == 0 or item.changes_answer is True else Verdict.PASS
        labels.append(label)
        rows.append(resolve(item, index) | {"has_referent": count > 0, "verdict": label})
    verdict = Verdict.INSUFFICIENT if observation.coverage == "unclear" else worst(labels)
    return verdict, {"coverage": observation.coverage, "reason": observation.reason, "targets": rows}


def depth_result(observation, index):
    if observation.main_question is None:
        require(observation.blocker is not None and observation.has_increment is None and
                observation.supported_scope is None and observation.c is None,
                "dependency.depth_blocker", "无法定位追问时必须说明阻塞且跳过后续步骤")
        return Verdict.INSUFFICIENT, Verdict.INSUFFICIENT
    require(observation.blocker is None and observation.main_question and observation.a and observation.b
            and observation.diary_refs and observation.has_increment is not None,
            "dependency.depth_path", "深度判断缺少主要追问、A/B、正文证据或推进观察")
    if observation.has_increment:
        require(observation.c and observation.supported_scope is not None,
                "dependency.depth_scope", "有新一步时需记录 C 及范围检查")
        return Verdict.PASS, Verdict.PASS if observation.supported_scope else Verdict.FAIL
    require(observation.c is None and observation.supported_scope is None,
            "dependency.depth_scope", "无新一步时应跳过范围检查")
    return Verdict.FAIL, Verdict.PASS


def assess(group, case, raw, grounding=None):
    schema = Grounding if group == "grounding" else Clarity
    try:
        observation = schema.model_validate_json(raw)
    except ValidationError as error:
        detail = ", ".join(f"{'.'.join(map(str, issue['loc'])) or 'response'}:{issue['type']}"
                           for issue in error.errors(include_input=False, include_url=False))
        raise InvalidObservation("structure.invalid_response", detail) from error
    index = evidence_index(case["diary"], case["question"])
    if group == "grounding":
        return grounding_result(observation, index)
    reference, references = reference_result(observation.reference, index)
    require(observation.wording.answer != "skipped", "dependency.wording", "措辞检查必须执行")
    step_labels = {"yes": Verdict.PASS, "no": Verdict.FAIL, "unclear": Verdict.INSUFFICIENT, "skipped": Verdict.PASS}
    clarity = worst([step_labels[observation.wording.answer], step_labels[observation.coherence.answer]])
    stalled, overreach = depth_result(observation.depth, index)
    if observation.depth.blocker in {"wording", "reference", "premise"}:
        related = {"wording": clarity, "reference": reference,
                   "premise": (grounding or {}).get("labels", {}).get("premise_grounding")}
        require(related[observation.depth.blocker] != Verdict.PASS,
                "dependency.depth_blocker", "深度阻塞与对应前置判断冲突")
    return {"labels": dict(zip(GROUPS[group], (reference, clarity, stalled, overreach))),
            "observations": {"reference": references, "wording": resolve(observation.wording, index),
                             "coherence": resolve(observation.coherence, index), "depth": resolve(observation.depth, index)}}


def offline_fixture(group, case):
    """A schema fixture, independent of the labels on the task."""
    index = evidence_index(case["diary"], case["question"])
    diary_ref = next((key for key in index if key.startswith("d")), None)
    question_ref = next(key for key in index if key.startswith("q"))
    base = {"question_refs": [question_ref], "diary_refs": [diary_ref] if diary_ref else [],
            "reason": "离线协议替身，仅用于验证执行"}
    if group == "grounding":
        data = {"coverage": "no_claims", "reason": base["reason"], "claims": []}
    else:
        data = {"reference": {"coverage": "no_reference", "reason": base["reason"], "targets": []},
                "wording": base | {"answer": "yes"}, "coherence": base | {"answer": "skipped"},
                "depth": base | {"main_question": None, "blocker": "other", "a": None, "b": None, "c": None,
                                 "has_increment": None, "supported_scope": None}}
    return json.dumps(data, ensure_ascii=False)
