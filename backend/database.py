"""
database.py — SQLAlchemy 引擎 + session 工厂
提供 get_db() 依赖注入
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from config import DATABASE_URL

engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_size=10, max_overflow=20)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    """FastAPI 依赖注入：每次请求一个独立 session，结束后自动关闭"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
