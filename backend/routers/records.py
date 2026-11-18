"""
routers/records.py — 思考记录 CRUD
替代原 diaries.py
"""
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status, Query, BackgroundTasks, Response
from sqlalchemy.orm import Session
from sqlalchemy import func

from database import get_db
from models.record import Record
from models.think_guidance import ThinkGuidance
from models.guidance_feedback import GuidanceFeedback
from models.user import User
from schemas.record import RecordCreate, RecordUpdate, RecordOut, RecordDate
from middleware.auth import get_current_user
from utils import fmt_datetime
from routers.profile import refresh_profile_background
from profile_state import invalidate_profile
from concurrency import guard_record, bump_user_revision
from echo_dependencies import invalidate_record_echoes

router = APIRouter(prefix="/api/records", tags=["记录"])


def _to_out(r: Record, has_guidance: bool = False) -> RecordOut:
    return RecordOut(
        id=r.id,
        revision=r.revision,
        user_id=r.user_id,
        title=r.title or "",
        content=r.content,
        record_date=r.record_date or "",
        keywords=r.keywords or [],
        is_deleted=r.is_deleted or False,
        has_guidance=has_guidance,
        created_at=fmt_datetime(r.created_at),
        updated_at=fmt_datetime(r.updated_at),
    )


def _guidance_id_set(db: Session, user_id: str, record_ids: List[str]) -> set:
    """批量查询哪些记录已有思考引导（避免 N+1）"""
    if not record_ids:
        return set()
    rows = (
        db.query(ThinkGuidance.record_id)
        .filter(
            ThinkGuidance.user_id == user_id,
            ThinkGuidance.record_id.in_(record_ids),
        )
        .distinct()
        .all()
    )
    return {row[0] for row in rows}


@router.get("", response_model=List[RecordOut])
def list_records(
    search: Optional[str] = Query(None, description="搜索关键词"),
    record_date: Optional[RecordDate] = Query(None),
    limit: Optional[int] = Query(None, ge=1, le=200, description="每页数量；不传则返回全部（兼容旧客户端）"),
    offset: int = Query(0, ge=0, description="偏移量"),
    response: Response = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取当前用户的所有记录（支持关键词搜索与分页）

    分页时返回 X-Total-Count 响应头（总数），前端据此判断是否还有更多。
    """
    query = db.query(Record).filter(
        Record.user_id == current_user.id,
        Record.is_deleted == False,
    )
    if search:
        query = query.filter(Record.content.contains(search, autoescape=True))
    if record_date:
        query = query.filter(Record.record_date == record_date)

    order = (Record.record_date.desc(), Record.created_at.desc(), Record.id.desc())
    if limit is not None:
        response.headers["X-Total-Count"] = str(query.count())
        records = query.order_by(*order).offset(offset).limit(limit).all()
    else:
        records = query.order_by(*order).all()

    guidance_ids = _guidance_id_set(db, current_user.id, [r.id for r in records])
    return [_to_out(r, r.id in guidance_ids) for r in records]


@router.get("/calendar")
def calendar_counts(
    month: str = Query(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Month counts are independent of timeline pagination; no diary text is loaded."""
    rows = db.query(Record.record_date, func.count(Record.id)).filter(
        Record.user_id == current_user.id, Record.is_deleted == False,
        Record.record_date.startswith(month + "-"),
    ).group_by(Record.record_date).all()
    return dict(rows)


@router.get("/on-this-day", response_model=List[RecordOut])
def on_this_day(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取历史上今天（同日不同年）的记录"""
    today = datetime.now().strftime("%m-%d")
    records = (
        db.query(Record)
        .filter(
            Record.user_id == current_user.id,
            Record.is_deleted == False,
        )
        .order_by(Record.record_date.desc())
        .all()
    )
    result = []
    for r in records:
        date_str = r.record_date or (r.created_at.strftime("%Y-%m-%d") if r.created_at else "")
        if len(date_str) >= 10:
            if date_str[5:] == today and date_str[:10] != datetime.now().strftime("%Y-%m-%d"):
                result.append(r)
    guidance_ids = _guidance_id_set(db, current_user.id, [r.id for r in result])
    return [_to_out(r, r.id in guidance_ids) for r in result]


@router.post("", response_model=RecordOut, status_code=status.HTTP_201_CREATED)
def create_record(
    body: RecordCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """创建新思考记录

    记录数达到 3 且为 10 的倍数时，后台静默刷新用户画像（不阻塞保存）。
    """
    now = datetime.now(timezone.utc)
    today_str = datetime.now().strftime("%Y-%m-%d")
    record = Record(
        id=str(uuid.uuid4()),
        user_id=current_user.id,
        title=body.title or "",
        content=body.content,
        record_date=body.record_date or today_str,
        keywords=[],
        is_deleted=False,
        created_at=now,
        updated_at=now,
    )
    db.add(record)
    bump_user_revision(db, current_user.id)
    db.commit()

    # 每 10 条记录静默刷新画像（后台任务，独立 session，异常静默）
    count = db.query(Record).filter(
        Record.user_id == current_user.id,
        Record.is_deleted == False,
    ).count()
    if count >= 3 and count % 10 == 0:
        background_tasks.add_task(refresh_profile_background, current_user.id)

    db.refresh(record)
    return _to_out(record)


@router.get("/{record_id}", response_model=RecordOut)
def get_record(
    record_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取单条记录"""
    record = (
        db.query(Record)
        .filter(Record.id == record_id, Record.user_id == current_user.id, Record.is_deleted == False)
        .first()
    )
    if not record:
        raise HTTPException(status_code=404, detail="记录不存在")
    return _to_out(record, record.id in _guidance_id_set(db, current_user.id, [record.id]))


@router.get("/{record_id}/neighbors")
def get_neighbors(
    record_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """按时间排序的相邻记录（上一篇/下一篇），用于详情页翻页导航"""
    record = (
        db.query(Record)
        .filter(Record.id == record_id, Record.user_id == current_user.id, Record.is_deleted == False)
        .first()
    )
    if not record:
        raise HTTPException(status_code=404, detail="记录不存在")

    ordered = (
        db.query(Record)
        .filter(Record.user_id == current_user.id, Record.is_deleted == False)
        .order_by(Record.record_date.desc(), Record.created_at.desc(), Record.id.desc())
        .all()
    )
    idx = next((i for i, r in enumerate(ordered) if r.id == record_id), None)

    def _brief(r: Record) -> dict:
        return {"id": r.id, "title": r.title or "", "record_date": r.record_date or ""}

    prev = ordered[idx + 1] if idx is not None and idx + 1 < len(ordered) else None
    next_ = ordered[idx - 1] if idx is not None and idx > 0 else None
    return {
        "prev": _brief(prev) if prev else None,
        "next": _brief(next_) if next_ else None,
    }


@router.put("/{record_id}", response_model=RecordOut)
def update_record(
    record_id: str,
    body: RecordUpdate,
    clear_guidance: bool = Query(False, description="是否清空已有的思考引导和回响"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """更新记录"""
    record = (
        db.query(Record)
        .filter(Record.id == record_id, Record.user_id == current_user.id, Record.is_deleted == False)
        .first()
    )
    if not record:
        raise HTTPException(status_code=404, detail="记录不存在")

    guard_record(db, record.id, current_user.id, body.revision,
                 values={"revision": Record.revision + 1})
    bump_user_revision(db, current_user.id)
    if body.title is not None:
        record.title = body.title
    content_changed = body.content is not None and body.content != record.content
    profile_changed = content_changed or (body.record_date is not None and body.record_date != record.record_date)
    if body.content is not None:
        record.content = body.content
    if body.record_date is not None:
        record.record_date = body.record_date
    record.updated_at = datetime.now(timezone.utc)

    # 任意更新使主记录及历史输入依赖失效；与版本变更在同一事务内。
    invalidate_record_echoes(db, current_user.id, record_id)
    # 正文变化同时清空关键词与概述缓存。
    if profile_changed:
        invalidate_profile(db, current_user.id)
    if content_changed:
        record.keywords = []
        record.ai_summary = None

    # 如果要求清空关联数据
    if clear_guidance:
        db.query(GuidanceFeedback).filter(GuidanceFeedback.record_id == record_id).delete()
        db.query(ThinkGuidance).filter(ThinkGuidance.record_id == record_id).delete()
    db.commit()

    db.refresh(record)
    return _to_out(record)


@router.delete("/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_record(
    record_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """删除记录：级联清理其思考引导与回响（物理删除，不可恢复）"""
    record = (
        db.query(Record)
        .filter(Record.id == record_id, Record.user_id == current_user.id, Record.is_deleted == False)
        .first()
    )
    if not record:
        raise HTTPException(status_code=404, detail="记录不存在")

    # 级联清理关联数据，避免孤儿残留
    guard_record(db, record.id, current_user.id, record.revision)
    bump_user_revision(db, current_user.id)
    invalidate_record_echoes(db, current_user.id, record_id)
    db.query(ThinkGuidance).filter(ThinkGuidance.record_id == record_id).delete()
    db.query(GuidanceFeedback).filter(GuidanceFeedback.record_id == record_id).delete()
    invalidate_profile(db, current_user.id)
    db.delete(record)
    db.commit()
    return None
