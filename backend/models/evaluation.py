"""Project evaluation assets, work queue, and model attempt history."""

from sqlalchemy import JSON, Boolean, Column, ForeignKey, Integer, String, Text, UniqueConstraint

from database import Base


class EvaluationAsset(Base):
    __tablename__ = "evaluation_assets"

    id = Column(String, primary_key=True)
    owner_id = Column(String, nullable=False, index=True)
    kind = Column(String, nullable=False)
    title = Column(String, nullable=False)
    parent_id = Column(String, ForeignKey("evaluation_assets.id"))
    fingerprint = Column(String, nullable=False)
    payload = Column(JSON, nullable=False)
    created_at = Column(String, nullable=False)


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"
    __table_args__ = (UniqueConstraint("owner_id", "operation_id"),)

    id = Column(String, primary_key=True)
    owner_id = Column(String, nullable=False, index=True)
    operation_id = Column(String, nullable=False)
    status = Column(String, nullable=False, index=True)
    plan = Column(JSON, nullable=False)
    requested = Column(JSON, nullable=False)
    provider_calls = Column(Integer, nullable=False, default=0)
    cancel_requested = Column(Boolean, nullable=False, default=False)
    worker_token = Column(String)
    lease_until = Column(Integer)
    result = Column(JSON)
    error = Column(String)
    created_at = Column(String, nullable=False)
    updated_at = Column(String, nullable=False)


class EvaluationTask(Base):
    __tablename__ = "evaluation_tasks"
    __table_args__ = (UniqueConstraint("run_id", "task_key"),)

    id = Column(String, primary_key=True)
    run_id = Column(String, ForeignKey("evaluation_runs.id"), nullable=False, index=True)
    task_key = Column(String, nullable=False)
    stage = Column(String, nullable=False)
    status = Column(String, nullable=False)
    payload = Column(JSON, nullable=False)
    result = Column(JSON)


class EvaluationAttempt(Base):
    __tablename__ = "evaluation_attempts"
    __table_args__ = (UniqueConstraint("task_id", "number"),)

    id = Column(String, primary_key=True)
    task_id = Column(String, ForeignKey("evaluation_tasks.id"), nullable=False, index=True)
    number = Column(Integer, nullable=False)
    status = Column(String, nullable=False)
    request = Column(JSON, nullable=False)
    response = Column(Text)
    error_code = Column(String)
    error_detail = Column(Text)
    trace = Column(JSON)
    regression_id = Column(String, ForeignKey("evaluation_regressions.id"), index=True)
    created_at = Column(String, nullable=False)


class EvaluationRegression(Base):
    __tablename__ = "evaluation_regressions"

    id = Column(String, primary_key=True)
    owner_id = Column(String, nullable=False, index=True)
    error_code = Column(String, nullable=False)
    payload = Column(JSON, nullable=False)
    created_at = Column(String, nullable=False)


class EvaluationReview(Base):
    __tablename__ = "evaluation_reviews"

    id = Column(String, primary_key=True)
    run_id = Column(String, ForeignKey("evaluation_runs.id"), nullable=False, index=True)
    payload = Column(JSON, nullable=False)
    created_at = Column(String, nullable=False)
