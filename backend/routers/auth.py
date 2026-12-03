"""
routers/auth.py — 注册 / 登录接口
POST /api/auth/register
POST /api/auth/login
GET  /api/auth/me
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status, Query
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session
from sqlalchemy import select, update
from passlib.context import CryptContext

from database import get_db
from models.user import User
from models.record import Record
from models.think_guidance import ThinkGuidance
from models.guidance_feedback import GuidanceFeedback
from models.echo import Echo
from models.ai_evaluation import AIEvaluation
from models.fault_snapshot import FaultSnapshot
from schemas.auth import RegisterRequest, LoginRequest, TokenResponse, UserOut, PreferencesUpdate, DeleteAccountRequest, UpdateProfileRequest
from ai.anonymize import normalize_words
from ai.client import TOKEN_LIMITS, TOKEN_MIN, TOKEN_MAX
from middleware.auth import create_jwt_token, get_current_user
from middleware.rate_limit import rate_limit_auth
from utils import fmt_datetime

router = APIRouter(prefix="/api/auth", tags=["认证"])

pwd_context = CryptContext(
    schemes=["pbkdf2_sha256", "bcrypt"],
    deprecated=["bcrypt"],
    pbkdf2_sha256__default_rounds=600_000,
)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return pwd_context.verify(plain, hashed)
    except (ValueError, TypeError):
        return False


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(rate_limit_auth)])
def register(body: RegisterRequest, db: Session = Depends(get_db)):
    """用户注册：用户名 + 密码 → 创建用户 → 返回 JWT"""
    # 检查用户名是否已存在
    existing = db.query(User).filter(User.username == body.username).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="用户名已被注册",
        )

    # 创建用户
    user = User(
        id=str(uuid.uuid4()),
        username=body.username,
        hashed_password=hash_password(body.password),
        nickname=body.nickname or body.username,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    # 签发 JWT
    token = create_jwt_token(user.id, user.username)

    return TokenResponse(
        access_token=token,
        user=UserOut(
            id=user.id,
            username=user.username,
            nickname=user.nickname,
            is_active=user.is_active,
            created_at=fmt_datetime(user.created_at),
        ),
    )


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(rate_limit_auth)])
def login(body: LoginRequest, db: Session = Depends(get_db)):
    """用户登录：验证用户名密码 → 返回 JWT"""
    user = db.query(User).filter(User.username == body.username).first()
    if not user or not verify_password(body.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="账户已被禁用",
        )

    # Legacy bcrypt cannot recover a suffix beyond 72 UTF-8 bytes. A successful
    # legacy login binds the complete supplied password to the new hash scheme.
    # Compare-and-swap avoids restoring credentials changed by another request.
    if pwd_context.needs_update(user.hashed_password):
        result = db.execute(update(User).where(
            User.id == user.id, User.hashed_password == user.hashed_password,
            User.is_active == True,
        ).values(hashed_password=hash_password(body.password)).execution_options(synchronize_session=False))
        if result.rowcount != 1:
            db.rollback()
            raise HTTPException(409, "账号凭据已更新，请重新登录")
        db.commit()
        db.refresh(user)

    token = create_jwt_token(user.id, user.username)

    return TokenResponse(
        access_token=token,
        user=UserOut(
            id=user.id,
            username=user.username,
            nickname=user.nickname,
            is_active=user.is_active,
            created_at=fmt_datetime(user.created_at),
        ),
    )


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    """获取当前登录用户信息（需 JWT）"""
    return UserOut(
        id=current_user.id,
        username=current_user.username,
        nickname=current_user.nickname,
        is_active=current_user.is_active,
        preferences=current_user.preferences or {},
        created_at=fmt_datetime(current_user.created_at),
    )


@router.put("/preferences", response_model=UserOut)
def update_preferences(
    body: PreferencesUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """更新用户偏好设置（AI 语气、自动引导开关、脱敏选项）"""
    changes = {}
    if body.ai_tone is not None:
        changes["ai_tone"] = body.ai_tone
    if body.auto_guidance is not None:
        changes["auto_guidance"] = body.auto_guidance
    if body.anonymize is not None:
        changes["anonymize"] = body.anonymize
    if body.sensitive_words is not None:
        changes["sensitive_words"] = normalize_words(body.sensitive_words)
    if body.max_tokens is not None:
        # 只接受五主功能 key，值钳制在安全范围，非法项丢弃
        normalized = {}
        for k, v in (body.max_tokens or {}).items():
            if k in TOKEN_LIMITS and isinstance(v, (int, float)):
                normalized[k] = max(TOKEN_MIN, min(TOKEN_MAX, int(v)))
        changes["max_tokens"] = normalized
    # Acquire the SQLite write lock before reading the JSON column directly.
    # Never merge from the authenticated ORM object's potentially stale snapshot.
    result = db.execute(update(User).where(
        User.id == current_user.id, User.is_active == True,
    ).values(updated_at=User.updated_at).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "账号状态已变化，请重新登录")
    prefs = dict(db.execute(select(User.preferences).where(User.id == current_user.id)).scalar_one() or {})
    if any(prefs.get(key) != body.expected[key] for key in changes):
        db.rollback()
        raise HTTPException(409, detail={
            "code": "preferences_conflict",
            "message": "设置已在其他页面修改，本次未保存，请核对后重试",
            "preferences": prefs,
        })
    prefs.update(changes)
    db.execute(update(User).where(User.id == current_user.id).values(
        preferences=prefs, updated_at=datetime.now(timezone.utc),
    ).execution_options(synchronize_session=False))
    db.commit()
    db.refresh(current_user)
    return UserOut(
        id=current_user.id,
        username=current_user.username,
        nickname=current_user.nickname,
        is_active=current_user.is_active,
        preferences=current_user.preferences,
        created_at=fmt_datetime(current_user.created_at),
    )


@router.put("/profile", response_model=UserOut)
def update_profile(
    body: UpdateProfileRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """修改用户名/昵称（用户名需唯一）"""
    if body.username is not None and body.username != current_user.username:
        existing = db.query(User).filter(User.username == body.username).first()
        if existing:
            raise HTTPException(status_code=409, detail="用户名已被占用")
        current_user.username = body.username
    if body.nickname is not None:
        current_user.nickname = body.nickname
    db.commit()
    db.refresh(current_user)
    return UserOut(
        id=current_user.id,
        username=current_user.username,
        nickname=current_user.nickname,
        is_active=current_user.is_active,
        preferences=current_user.preferences or {},
        created_at=fmt_datetime(current_user.created_at),
    )


# ============================================================
# 数据导出 / 账号注销（数据自助管理）
# ============================================================

def _row_to_dict(obj) -> dict:
    """ORM 行 → 可 JSON 序列化的 dict（datetime 转 ISO 字符串）"""
    result = {}
    for col in obj.__table__.columns:
        value = getattr(obj, col.name)
        if isinstance(value, datetime):
            value = value.isoformat()
        result[col.name] = value
    return result


def _summary_sections(summary) -> list:
    """Readable exports share the displayed summary fields; JSON stays lossless.

    Legacy thinker quotes have no verified source and are not republished here.
    """
    if not isinstance(summary, dict):
        return []
    return [(label, summary[key]) for key, label in (
        ("mirror", "我看见"), ("blind_spot", "可能没注意到的"),
        ("thread", "值得继续想的问题"),
    ) if isinstance(summary.get(key), str) and summary[key].strip()]


def _build_markdown(data: dict) -> str:
    """生成 Markdown 格式导出（人可读的日记归档）"""
    lines = [
        "# MindTrace 导出",
        "",
        f"> 导出时间：{data['exported_at']}",
        f"> 用户：{data['user']['username']}",
        "",
    ]
    records_by_id = {r["id"]: r for r in data["records"]}
    guidances_by_record: dict = {}
    for g in data["think_guidances"]:
        guidances_by_record.setdefault(g["record_id"], []).append(g)
    echos_by_record: dict = {}
    for e in data["echos"]:
        echos_by_record.setdefault(e["record_id"], []).append(e)

    for r in data["records"]:
        lines.append(f"## {r.get('record_date') or '未知日期'} · {r.get('title') or '无标题'}")
        lines.append("")
        lines.append(r.get("content") or "")
        lines.append("")

        for g in guidances_by_record.get(r["id"], []):
            lines.append("### 思考引导")
            for q in g.get("questions") or []:
                lines.append(f"- {q.get('text', '')}")
                if q.get("answer"):
                    lines.append(f"  - 回答：{q['answer']}")
                if q.get("follow_up"):
                    lines.append(f"  - 追问：{q['follow_up']}")
            lines.append("")
            summary = _summary_sections(g.get("insight_summary"))
            if summary:
                lines.extend(["### 洞察总结", ""])
                for label, text in summary:
                    lines.extend([f"#### {label}", "", text, ""])

        for e in echos_by_record.get(r["id"], []):
            if e.get("echo_content"):
                lines.append("### 回响")
                lines.append(e["echo_content"])
                lines.append("")

    return "\n".join(lines)


def _build_txt(data: dict) -> str:
    """生成纯文本格式导出（通用兼容）"""
    lines = [
        "MindTrace 导出",
        f"导出时间：{data['exported_at']}",
        f"用户：{data['user']['username']}",
        "=" * 40,
        "",
    ]
    records_by_id = {r["id"]: r for r in data["records"]}
    guidances_by_record: dict = {}
    for g in data["think_guidances"]:
        guidances_by_record.setdefault(g["record_id"], []).append(g)
    echos_by_record: dict = {}
    for e in data["echos"]:
        echos_by_record.setdefault(e["record_id"], []).append(e)

    for r in data["records"]:
        lines.append(f"[{r.get('record_date') or '未知日期'}] {r.get('title') or '无标题'}")
        lines.append("-" * 40)
        lines.append(r.get("content") or "")
        lines.append("")
        for g in guidances_by_record.get(r["id"], []):
            lines.append("[思考引导]")
            for q in g.get("questions") or []:
                lines.append(f"- {q.get('text', '')}")
                if q.get("answer"):
                    lines.append(f"  回答：{q['answer']}")
                if q.get("follow_up"):
                    lines.append(f"  追问：{q['follow_up']}")
            lines.append("")
            summary = _summary_sections(g.get("insight_summary"))
            if summary:
                lines.append("[洞察总结]")
                for label, text in summary:
                    lines.extend([f"{label}：", text, ""])
        for e in echos_by_record.get(r["id"], []):
            if e.get("echo_content"):
                lines.append("[回响]")
                lines.append(e["echo_content"])
                lines.append("")
        lines.append("")

    return "\n".join(lines)


@router.get("/export")
def export_data(
    format: str = Query("json", pattern="^(json|md|txt)$", description="导出格式"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """导出当前用户的全部数据（记录/引导/回响），支持 JSON / Markdown / TXT"""
    records = db.query(Record).filter(Record.user_id == current_user.id).all()
    guidances = db.query(ThinkGuidance).filter(ThinkGuidance.user_id == current_user.id).all()
    echos = db.query(Echo).filter(Echo.user_id == current_user.id).all()

    data = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "user": {
            "username": current_user.username,
            "nickname": current_user.nickname,
            "preferences": current_user.preferences or {},
            "memory": current_user.memory or "",
            "created_at": fmt_datetime(current_user.created_at),
        },
        "records": [_row_to_dict(r) for r in records],
        "think_guidances": [_row_to_dict(g) for g in guidances],
        "echos": [_row_to_dict(e) for e in echos],
        "guidance_feedback": [_row_to_dict(item) for item in db.query(GuidanceFeedback).filter_by(user_id=current_user.id).all()],
    }
    date_str = datetime.now(timezone.utc).strftime("%Y%m%d")

    if format == "md":
        return Response(
            content=_build_markdown(data),
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="mindtrace-export-{date_str}.md"'},
        )
    if format == "txt":
        return Response(
            content=_build_txt(data),
            media_type="text/plain",
            headers={"Content-Disposition": f'attachment; filename="mindtrace-export-{date_str}.txt"'},
        )
    return JSONResponse(
        content=data,
        headers={"Content-Disposition": f'attachment; filename="mindtrace-export-{date_str}.json"'},
    )


@router.delete("/account")
def delete_account(
    body: DeleteAccountRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """注销账号：密码确认后级联删除全部数据（记录/引导/回响/评估/故障快照）"""
    if not verify_password(body.password, current_user.hashed_password):
        raise HTTPException(status_code=401, detail="密码错误，无法注销账号")

    user_id = current_user.id
    db.query(Echo).filter(Echo.user_id == user_id).delete()
    db.query(ThinkGuidance).filter(ThinkGuidance.user_id == user_id).delete()
    db.query(GuidanceFeedback).filter(GuidanceFeedback.user_id == user_id).delete()
    db.query(Record).filter(Record.user_id == user_id).delete()
    db.query(AIEvaluation).filter(AIEvaluation.user_id == user_id).delete()
    db.query(FaultSnapshot).filter(FaultSnapshot.user_id == user_id).delete()
    from evaluations.store import delete_owner_data

    delete_owner_data(db, user_id)
    db.query(User).filter(User.id == user_id).delete()
    db.commit()

    return {"success": True, "message": "账号已注销，全部数据已删除"}
