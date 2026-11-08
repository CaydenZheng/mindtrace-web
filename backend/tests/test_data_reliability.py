"""N1/N2/N3: field-level preferences, client edit versions and full passwords."""
import uuid

import pytest
from fastapi import HTTPException
from passlib.hash import bcrypt
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
from models.user import User
from models.record import Record
from models.echo import Echo
from models.think_guidance import ThinkGuidance
from routers.auth import hash_password, verify_password, update_preferences, login
from routers.records import update_record
from schemas.auth import PreferencesUpdate, LoginRequest
from schemas.record import RecordUpdate


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine("sqlite:///" + (tmp_path / "reliability.db").as_posix())
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    with factory() as a, factory() as b:
        user = User(id=str(uuid.uuid4()), username="synthetic", hashed_password="unused",
                    preferences={"anonymize": False, "ai_tone": "gentle", "sensitive_words": ["旧词"]})
        a.add(user)
        a.add(Record(id="r", user_id=user.id, content="最初正文"))
        a.commit()
        other = b.get(User, user.id)
        yield a, b, user, other
    engine.dispose()


@pytest.mark.parametrize("field,value", [
    ("ai_tone", "professional"), ("sensitive_words", ["新词"]),
    ("max_tokens", {"echo": 3000}), ("auto_guidance", True),
])
@pytest.mark.parametrize("privacy_first", [True, False])
def test_concurrent_distinct_settings_preserve_privacy(sessions, field, value, privacy_first):
    a, b, user, other = sessions
    expected = other.preferences.get(field)
    privacy = PreferencesUpdate(anonymize=True, expected={"anonymize": False})
    second = PreferencesUpdate(**{field: value}, expected={field: expected})
    if privacy_first:
        update_preferences(privacy, a, user)
        update_preferences(second, b, other)
    else:
        update_preferences(second, b, other)
        update_preferences(privacy, a, user)
    a.expire_all()
    assert a.get(User, user.id).preferences["anonymize"] is True
    assert a.get(User, user.id).preferences[field] == value


@pytest.mark.parametrize("field,first,second", [
    ("anonymize", True, False), ("sensitive_words", ["甲词"], ["乙词"]),
    ("max_tokens", {"echo": 3000}, {}),
])
def test_stale_same_field_conflicts_without_partial_update(sessions, field, first, second):
    a, b, user, other = sessions
    expected = other.preferences.get(field)
    update_preferences(PreferencesUpdate(**{field: first}, expected={field: expected}), a, user)
    with pytest.raises(HTTPException) as error:
        update_preferences(PreferencesUpdate(**{field: second, "ai_tone": "concise"},
                                            expected={field: expected, "ai_tone": "gentle"}), b, other)
    assert error.value.status_code == 409
    assert error.value.detail["code"] == "preferences_conflict"
    a.expire_all()
    assert user.preferences[field] == first
    assert user.preferences["ai_tone"] == "gentle"
    # A deliberate retry with the displayed server baseline can apply the edit.
    update_preferences(PreferencesUpdate(**{field: second}, expected={field: first}), b, other)
    a.refresh(user)
    assert user.preferences[field] == second


def test_settings_require_baseline_and_preserve_unknown_keys(auth_client, db_session):
    user = db_session.query(User).one()
    user.preferences = {"future_option": {"keep": True}}
    db_session.commit()
    assert auth_client.put("/api/auth/preferences", json={"anonymize": True}).status_code == 422
    assert auth_client.put("/api/auth/preferences", json={"anonymize": True, "expected": {}}).status_code == 422
    response = auth_client.put("/api/auth/preferences", json={"anonymize": True, "expected": {"anonymize": None}})
    assert response.status_code == 200
    assert response.json()["preferences"] == {"future_option": {"keep": True}, "anonymize": True}


@pytest.mark.parametrize("password,wrong", [
    ("a" * 71 + "x", "a" * 71 + "y"),
    ("a" * 72 + "first", "a" * 72 + "other"),
    ("中" * 24 + "甲", "中" * 24 + "乙"),
    ("中" * 128, "中" * 127 + "文"),
])
def test_new_hash_verifies_complete_password(password, wrong):
    hashed = hash_password(password)
    assert hashed.startswith("$pbkdf2-sha256$600000$")
    assert len(hashed) <= 128
    assert verify_password(password, hashed)
    assert not verify_password(wrong, hashed)


@pytest.mark.parametrize("password", ["legacy-pass", "中" * 24 + "原尾部"])
def test_legacy_login_upgrades_and_enforces_full_password(client, db_session, password):
    original = bcrypt.hash(password)
    if len(password.encode("utf-8")) > 72:
        # The legacy hash cannot distinguish these suffixes; only migration can
        # establish a full-password baseline for subsequent logins.
        assert verify_password(password + "changed", original)
    user = User(id="legacy", username="legacy", hashed_password=original)
    db_session.add(user)
    db_session.commit()
    assert client.post("/api/auth/login", json={"username": "legacy", "password": "incorrect"}).status_code == 401
    db_session.refresh(user)
    assert user.hashed_password == original
    response = client.post("/api/auth/login", json={"username": "legacy", "password": password})
    assert response.status_code == 200
    db_session.refresh(user)
    assert user.hashed_password.startswith("$pbkdf2-sha256$")
    upgraded = user.hashed_password
    assert verify_password(password, upgraded)
    assert not verify_password(password + "changed", upgraded)
    assert client.post("/api/auth/login", json={"username": "legacy", "password": password}).status_code == 200
    db_session.refresh(user)
    assert user.hashed_password == upgraded


def test_registration_and_account_delete_use_full_password(client, db_session):
    password = "a" * 72 + "correct"
    response = client.post("/api/auth/register", json={"username": "long-pass", "password": password})
    assert response.status_code == 201
    client.headers["Authorization"] = "Bearer " + response.json()["access_token"]
    assert client.post("/api/auth/login", json={"username": "long-pass", "password": "a" * 72 + "wrong"}).status_code == 401
    assert client.request("DELETE", "/api/auth/account", json={"password": "a" * 72 + "wrong"}).status_code == 401
    assert db_session.query(User).count() == 1
    assert client.request("DELETE", "/api/auth/account", json={"password": password}).status_code == 200


def test_password_upgrade_does_not_restore_concurrently_changed_hash(sessions, monkeypatch):
    a, b, user, other = sessions
    user.hashed_password = bcrypt.hash("legacy-pass")
    a.commit()
    replacement = hash_password("new-secret")
    real_hash = hash_password

    def during_upgrade(password):
        other.hashed_password = replacement
        b.commit()
        return real_hash(password)

    monkeypatch.setattr("routers.auth.hash_password", during_upgrade)
    with pytest.raises(HTTPException) as error:
        login(LoginRequest(username="synthetic", password="legacy-pass"), a)
    assert error.value.status_code == 409
    a.refresh(user)
    assert user.hashed_password == replacement


def test_disabled_legacy_account_is_not_upgraded(client, db_session):
    original = bcrypt.hash("legacy-pass")
    db_session.add(User(id="disabled", username="disabled", hashed_password=original, is_active=False))
    db_session.commit()
    assert client.post("/api/auth/login", json={"username": "disabled", "password": "legacy-pass"}).status_code == 403
    assert db_session.get(User, "disabled").hashed_password == original
