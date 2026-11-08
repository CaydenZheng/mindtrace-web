"""Profile ownership rules shared by record writes and AI publishers."""
import json

from sqlalchemy import select, update
from models.user import User

FIELDS = ("trait_description", "mental_model")


def parse_memory(raw):
    if not raw:
        return {"trait_description": "", "mental_model": None}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {"trait_description": "", "mental_model": None}
    except (ValueError, TypeError):
        return {"trait_description": raw, "mental_model": None}


def manual_fields(profile):
    values = profile.get("manual_fields", [])
    return [field for field in FIELDS if isinstance(values, list) and field in values]


def manual_context(profile):
    return {field: profile.get(field) for field in manual_fields(profile)}


def invalidate_profile(db, user_id):
    """Caller already owns the SQLite write lock; never republish stale ORM memory.

    Old profiles have no provenance, so all nonmanual fields are invalidated.
    Manual corrections are explicit user data and survive record deletion.
    """
    raw = db.execute(select(User.memory).where(User.id == user_id)).scalar_one()
    if not raw:
        return
    profile = parse_memory(raw)
    preserved = manual_context(profile)
    profile = {
        "trait_description": preserved.get("trait_description", ""),
        "mental_model": preserved.get("mental_model"),
        "manual_fields": manual_fields(profile),
        "needs_refresh": True,
        "last_updated": "",
    }
    db.execute(update(User).where(User.id == user_id).values(
        memory=json.dumps(profile, ensure_ascii=False),
    ).execution_options(synchronize_session=False))
