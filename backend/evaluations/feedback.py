"""Build task inputs from owned feedback events and their original snapshots."""

from sqlalchemy import select

from evaluations.plans import Case, DatasetInput, Variant
from models.guidance_feedback import GuidanceFeedback
from models.think_guidance import ThinkGuidance


def from_feedback(db, owner_id, title, groups, reviewed_comments):
    events = db.scalars(select(GuidanceFeedback).where(GuidanceFeedback.user_id == owner_id,
                        GuidanceFeedback.record_id.in_(groups)).order_by(
                            GuidanceFeedback.created_at, GuidanceFeedback.id)).all()
    snapshots = {g.id: g.generation_snapshot for g in db.scalars(select(ThinkGuidance).where(
        ThinkGuidance.user_id == owner_id, ThinkGuidance.record_id.in_(groups)))}
    ratings, pairs, skipped = {}, {}, []
    for event in events:
        source = event.source_question or {}
        rating = event.request.get("rating")
        if source.get("id") and rating in {"accepted", "rejected"}:
            ratings[source["id"]] = rating
    for event in events:
        if event.action != "regenerate" or event.status != "succeeded":
            continue
        questions = [event.source_question or {}, event.result_question or {}]
        contexts = [snapshots.get(question.get("generation_id")) for question in questions]
        if any(not ctx or not ctx.get("content") or not any(
                stored.get("id") == question.get("id") and stored.get("text") == question.get("text")
                for stored in ctx.get("outputs", [])) for ctx, question in zip(contexts, questions)):
            skipped.append({"event": event.id, "reason": "missing_or_mismatched_snapshot"})
            continue
        a, b = contexts
        if a["content"] != b["content"] or a.get("record_revision") != b.get("record_revision"):
            skipped.append({"event": event.id, "reason": "different_diary_revision"})
            continue
        if event.request.get("comment", "").strip() and event.id not in reviewed_comments:
            skipped.append({"event": event.id, "reason": "comment_requires_context_review"})
            continue
        group = groups[event.record_id]
        variants = {arm: Variant(question=row["text"], generation_id=row["generation_id"], question_id=row["id"],
                                 acceptance=ratings.get(row["id"])) for arm, row in zip(("a", "b"), questions)}
        pairs[tuple(question["id"] for question in questions)] = Case(
            id=event.id, group_id=group.group_id, partition=group.partition, diary=a["content"],
            variants=variants, preference={None: None, "old": "a", "new": "b", "tie": "tie",
                                           "both_bad": "both_bad"}[event.comparison],
            author_comment=event.request.get("comment", ""),
            source={"feedback_id": event.id, "record_id": event.record_id})
    return DatasetInput(title=title, origin="author", cases=list(pairs.values())), skipped
