"""Invalidate stored echoes in the same write transaction as record changes."""
from sqlalchemy import func, or_, select

from models.echo import Echo


def invalidate_record_echoes(db, user_id, record_id):
    """Remove whole derived results, never just their links or snippets.

    Legacy echoes lack the complete input list, so any edit/delete invalidates
    that user's legacy echoes. New echoes only expire when an input changes.
    The caller must already hold the SQLite write lock and commit atomically.
    """
    inputs = func.json_each(Echo.input_record_ids).table_valued("value")
    references_record = select(1).select_from(inputs).where(
        inputs.c.value == record_id,
    ).correlate(Echo).exists()
    db.query(Echo).filter(
        Echo.user_id == user_id,
        or_(Echo.record_id == record_id, Echo.input_record_ids.is_(None),
            references_record),
    ).delete(synchronize_session=False)
