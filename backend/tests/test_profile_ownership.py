import json

import pytest

from models.user import User
from routers.profile import _profile_limiter


def seed_profile(db, **values):
    user = db.query(User).one()
    user.memory = json.dumps({"trait_description": "旧的 AI 描述", "mental_model": {"core_themes": ["旧主题"]}, **values})
    db.commit()
    return user


@pytest.mark.parametrize("action", ["delete", "content", "date"])
def test_record_change_forgets_ai_but_keeps_manual(auth_client, create_record, db_session, action):
    rid, _ = create_record("原始内容")
    seed_profile(db_session, trait_description="用户亲自纠正", manual_fields=["trait_description"])
    if action == "delete":
        response = auth_client.delete(f"/api/records/{rid}")
        assert response.status_code == 204
    else:
        fields = {"content": "修改后的内容"} if action == "content" else {"record_date": "2026-11-08"}
        assert auth_client.put(f"/api/records/{rid}", json={"revision": 0, **fields}).status_code == 200
    profile = auth_client.get("/api/profile").json()
    assert profile["trait_description"] == "用户亲自纠正"
    assert profile["mental_model"] is None
    assert profile["needs_refresh"] is True
    memory = auth_client.get("/api/memory/profile").json()["profile"]
    assert "旧主题" not in memory


def test_legacy_profile_is_cleared_and_title_edit_does_not_clear(auth_client, create_record, db_session):
    rid, _ = create_record("原始内容")
    seed_profile(db_session)
    assert auth_client.put(f"/api/records/{rid}", json={"revision": 0, "title": "只改标题"}).status_code == 200
    assert auth_client.get("/api/profile").json()["trait_description"] == "旧的 AI 描述"
    assert auth_client.delete(f"/api/records/{rid}").status_code == 204
    assert auth_client.get("/api/profile").json()["trait_description"] == ""


def test_manual_fields_survive_refresh_and_can_be_released(auth_client, create_record, db_session, monkeypatch):
    for i in range(3):
        create_record(f"今天下班后休息了，第 {i} 条人工记录。")
    seed_profile(db_session)
    saved = auth_client.put("/api/profile", json={"trait_description": "这是我的修正"})
    assert saved.status_code == 200
    assert saved.json()["manual_fields"] == ["trait_description"]
    messages = []
    async def ai(outbound, **kwargs):
        messages.append(str(outbound))
        return json.dumps({"trait_description": "近期记录提到休息。", "mental_model": None}), 1
    monkeypatch.setattr("routers.profile.call_ai_with_retry", ai)
    _profile_limiter._store.clear()
    response = auth_client.post("/api/profile/refresh")
    assert response.status_code == 200, response.text
    assert response.json()["trait_description"] == "这是我的修正"
    assert "旧主题" not in messages[0]
    assert "这是我的修正" in messages[0]
    # Compression must not silently overwrite a manual correction either.
    assert auth_client.post("/api/memory/compress", json={"conversation_history": "人工对话内容"}).status_code == 409
    released = auth_client.put("/api/profile", json={"reset_manual_fields": ["trait_description"]})
    assert released.status_code == 200
    assert released.json()["trait_description"] == ""
    assert released.json()["manual_fields"] == []
    _profile_limiter._store.clear()
    assert auth_client.post("/api/profile/refresh").json()["trait_description"] == "近期记录提到休息。"


def test_manual_empty_values_and_conflicting_reset(auth_client):
    result = auth_client.put("/api/profile", json={"trait_description": "", "mental_model": None})
    assert result.status_code == 200
    assert set(result.json()["manual_fields"]) == {"trait_description", "mental_model"}
    assert auth_client.put("/api/profile", json={"trait_description": "冲突", "reset_manual_fields": ["trait_description"]}).status_code == 422


def test_failed_record_update_does_not_invalidate_profile(auth_client, create_record, db_session):
    rid, _ = create_record("原始内容")
    seed_profile(db_session)
    for revision, expected in [(99, 409), (-1, 422)]:
        assert auth_client.put(f"/api/records/{rid}", json={"revision": revision, "content": "未写入正文"}).status_code == expected
        assert auth_client.get("/api/profile").json()["trait_description"] == "旧的 AI 描述"
