"""Short SQLite write transactions; never hold a write lock while awaiting AI."""
from fastapi import HTTPException
from sqlalchemy import update

from models.record import Record
from models.think_guidance import ThinkGuidance
from models.user import User
from ai.tracing import record, traced


def conflict(db):
    record("state_conflict", http_status=409)
    db.rollback()
    raise HTTPException(409, "内容已变化，本次结果未保存，请刷新后重试")


@traced("guard_record")
def guard_record(db, record_id, user_id, revision, *, generation=None, values=None):
    """Acquire the write lock with a version check; caller commits derived data too."""
    statement = update(Record).where(
        Record.id == record_id, Record.user_id == user_id,
        Record.revision == revision, Record.is_deleted == False,
    )
    updates = {"revision": Record.revision, "updated_at": Record.updated_at}
    updates.update(values or {})
    if generation:
        column_name, expected = generation
        column = getattr(Record, column_name)
        statement = statement.where(column == expected)
        updates[column_name] = column + 1
    result = db.execute(statement.values(**updates).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        conflict(db)


@traced("update_guidance")
def update_guidance(db, guidance_id, user_id, revision, values):
    result = db.execute(update(ThinkGuidance).where(
        ThinkGuidance.id == guidance_id, ThinkGuidance.user_id == user_id,
        ThinkGuidance.revision == revision,
    ).values(**values, revision=ThinkGuidance.revision + 1).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        conflict(db)


def bump_user_revision(db, user_id):
    result = db.execute(update(User).where(User.id == user_id).values(
        data_revision=User.data_revision + 1,
    ).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        conflict(db)


@traced("update_memory")
def update_memory(db, user_id, revision, memory):
    result = db.execute(update(User).where(
        User.id == user_id, User.data_revision == revision, User.is_active == True,
    ).values(memory=memory, data_revision=User.data_revision + 1).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        conflict(db)
