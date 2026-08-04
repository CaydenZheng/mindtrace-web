"""
routers/auth.py — 注册 / 登录接口
POST /api/auth/register
POST /api/auth/login
GET  /api/auth/me
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from passlib.context import CryptContext

from database import get_db
from models.user import User
from schemas.auth import RegisterRequest, LoginRequest, TokenResponse, UserOut, PreferencesUpdate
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
