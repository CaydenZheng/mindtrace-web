"""
conftest.py — pytest 全局夹具（backend/ 根目录）
- 必须在导入任何应用模块前设置测试环境变量
- 测试数据库：SQLite 内存库（StaticPool 单连接），通过 dependency_overrides 替换 get_db
- 所有 AI 调用在测试中均被 mock，不依赖真实 API key
"""
import os
import tempfile

# ---- 环境变量（必须先于 main/config 导入） ----
os.environ.setdefault("JWT_SECRET", "pytest-secret-key-not-for-production")
os.environ.setdefault("AI_API_KEY", "")  # 测试统一 mock AI 调用；缺省空串不触发真实请求
os.environ["SENTRY_DSN"] = ""  # Tests must never send synthetic errors to production monitoring.
# 测试库指向临时目录（get_db 会被 dependency_overrides 替换为内存库，
# 此 URL 仅保证 database.py 的 engine 能正常创建，绝不触碰真实 db 文件）
_TEST_DIR = tempfile.mkdtemp(prefix="mindtrace-pytest-")
os.environ["DATABASE_URL"] = "sqlite:///" + _TEST_DIR.replace("\\", "/") + "/unused.db"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base, get_db
import models  # noqa: F401,F403 — 导入所有模型，注册全部表
from main import app


@pytest.fixture()
def db_engine():
    """每个测试独立的 SQLite 内存库（单连接，保证隔离）"""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)


@pytest.fixture()
def db_session(db_engine):
    """测试会话（与 TestClient 共享，请求内 commit 对测试可见）"""
    Session = sessionmaker(bind=db_engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture()
def client(db_session):
    """TestClient，get_db 依赖指向测试内存库"""
    from middleware.rate_limit import auth_limiter
    auth_limiter.reset()  # 每个测试独立限流桶（避免测试间累计误触发 429）

    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def auth_client(client):
    """注册一个测试用户并注入 Bearer token"""
    resp = client.post(
        "/api/auth/register",
        json={"username": "tester", "password": "secret123"},
    )
    assert resp.status_code == 201, resp.text
    token = resp.json()["access_token"]
    client.headers.update({"Authorization": f"Bearer {token}"})
    return client


@pytest.fixture()
def create_record(auth_client):
    """创建记录的快捷工厂，返回 (record_id, 响应体)"""
    def _create(content: str, title: str = "", record_date: str = "2026-08-01"):
        resp = auth_client.post(
            "/api/records",
            json={"title": title, "content": content, "record_date": record_date},
        )
        assert resp.status_code == 201, resp.text
        return resp.json()["id"], resp.json()
    return _create
