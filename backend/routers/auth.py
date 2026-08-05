"""
routers/auth.py — 注册 / 登录接口
POST /api/auth/register
POST /api/auth/login
GET  /api/auth/me
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from passlib.context import CryptContext

from database import get_db
from models.user import User
from models.record import Record
from models.think_guidance import ThinkGuidance
from models.echo import Echo
from models.ai_evaluation import AIEvaluation
from models.fault_snapshot import FaultSnapshot
from schemas.auth import RegisterRequest, LoginRequest, TokenResponse, UserOut, PreferencesUpdate, DeleteAccountRequest, UpdateProfileRequest
from middleware.auth import create_jwt_token, get_current_user
from middleware.rate_limit import rate_limit_auth
from utils import fmt_datetime

router = APIRouter(prefix="/api/auth", tags=["认证"])

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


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
    prefs = dict(current_user.preferences or {})
    if body.ai_tone is not None:
        prefs["ai_tone"] = body.ai_tone
    if body.auto_guidance is not None:
        prefs["auto_guidance"] = body.auto_guidance
    if body.anonymize is not None:
        prefs["anonymize"] = body.anonymize
    current_user.preferences = prefs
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


@router.get("/export")
def export_data(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """导出当前用户的全部数据（记录/引导/回响），以 JSON 下载"""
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
    }
    filename = f"mindtrace-export-{datetime.now(timezone.utc).strftime('%Y%m%d')}.json"
    return JSONResponse(
        content=data,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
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
    db.query(Record).filter(Record.user_id == user_id).delete()
    db.query(AIEvaluation).filter(AIEvaluation.user_id == user_id).delete()
    db.query(FaultSnapshot).filter(FaultSnapshot.user_id == user_id).delete()
    db.query(User).filter(User.id == user_id).delete()
    db.commit()

    return {"success": True, "message": "账号已注销，全部数据已删除"}
