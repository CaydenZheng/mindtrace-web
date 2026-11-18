"""Validate provider output before it can be displayed or persisted.

These checks measure structure and safety, not semantic insight quality.
"""
import json
import re
from typing import Literal, Optional, Type

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ai.safety import check_safety
from ai.tracing import record


class OutputModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", str_strip_whitespace=True)


class Question(OutputModel):
    text: str = Field(min_length=1)
    style: Literal["explore", "connect", "challenge", "perspective"] = "explore"


class QuestionsOutput(OutputModel):
    main_question: Question
    extended_questions: list[Question] = Field(default_factory=list, max_length=2)
    focus_topic: str = ""


class FollowUpContent(OutputModel):
    text: str = Field(min_length=1)


class FollowUpOutput(OutputModel):
    content: FollowUpContent


class SummaryContent(OutputModel):
    mirror: str = Field(min_length=1)
    blind_spot: str = ""
    thread: str = ""
    thinker_echo: Optional[dict] = None


class SummaryOutput(OutputModel):
    content: SummaryContent


class HistorySnippet(OutputModel):
    date: str = ""
    excerpt: str = Field(min_length=1)


class EchoOutput(OutputModel):
    connection: str
    history_snippets: Optional[list[HistorySnippet]] = None
    thinker_echo: Optional[dict] = None
    selected_indices: list[int]


class MentalModel(OutputModel):
    core_themes: list[str] = Field(default_factory=list)
    typical_patterns: list[str] = Field(default_factory=list)
    growth_edges: list[str] = Field(default_factory=list)
    recurring_tensions: list[str] = Field(default_factory=list)


class ProfileOutput(OutputModel):
    trait_description: str = Field(min_length=1)
    mental_model: Optional[MentalModel]  # Required: omission is not an explicit null.


def parse_complete_object(raw: str) -> Optional[dict]:
    """Only a complete JSON document (optionally fenced), never partial repair."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    fence = re.fullmatch(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if fence:
        text = fence.group(1)
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except (ValueError, TypeError):
        return None


def validate_output(raw: str, schema: Type[OutputModel]) -> Optional[dict]:
    if not raw or not check_safety(raw).safe:
        record("output_validation", schema=schema.__name__, accepted=False, reason="empty_or_safety")
        return None
    try:
        parsed = schema.model_validate(parse_complete_object(raw)).model_dump()
        # Decode escaped Unicode before checking displayed strings too.
        accepted = check_safety(json.dumps(parsed, ensure_ascii=False)).safe
        record("output_validation", schema=schema.__name__, accepted=accepted)
        return parsed if accepted else None
    except ValidationError:
        record("output_validation", schema=schema.__name__, accepted=False, reason="schema")
        return None
