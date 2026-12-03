"""Generation output contract shared by the product and evaluation."""

from ai.harness import EvaluationResult, _extract_keywords, evaluate_generate_question, get_fallback_question
from ai.output import QuestionsOutput, validate_output


def select_questions(raw, diary, recent_questions, *, fallback_factory=get_fallback_question):
    parsed = validate_output(raw, QuestionsOutput)
    evaluation = (evaluate_generate_question(raw, _extract_keywords([{"content": diary}]), recent_questions)
                  if parsed else EvaluationResult())
    accepted = parsed is not None and evaluation.level == "white"
    if accepted:
        return [parsed["main_question"], *parsed["extended_questions"]], evaluation, True
    fallback = fallback_factory()
    return [{"text": fallback["question"], "style": "perspective"}], evaluation, False
