"""
test_health.py — 健康检查 + 关键路由冒烟（不依赖真实 AI API key）
覆盖：/api/health、auth 注册登录、records CRUD、think-guidance 主流程（AI 调用 mock）
"""
import pytest

from models.user import User
from models.record import Record
from models.think_guidance import ThinkGuidance
from models.echo import Echo

# ============================================================
# 健康检查
# ============================================================

class TestHealth:
    def test_health_ok(self, client):
        resp = client.get("/api/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        # 加深后的健康检查应带依赖探测
        assert body["database"] == "ok"
        assert "ai_configured" in body
        assert body["ai_configured"] is False  # 测试环境无 AI_API_KEY


# ============================================================
# 认证
# ============================================================

class TestAuth:
    def test_register_and_me(self, client):
        resp = client.post(
            "/api/auth/register",
            json={"username": "alice", "password": "pass1234"},
        )
        assert resp.status_code == 201
        token = resp.json()["access_token"]
        assert token

        me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json()["username"] == "alice"

    def test_duplicate_register_conflict(self, auth_client, client):
        resp = client.post(
            "/api/auth/register",
            json={"username": "tester", "password": "pass1234"},
        )
        assert resp.status_code == 409

    def test_login_wrong_password(self, client):
        client.post("/api/auth/register", json={"username": "bob", "password": "pass1234"})
        resp = client.post("/api/auth/login", json={"username": "bob", "password": "wrongpass"})
        assert resp.status_code == 401

    def test_update_profile(self, auth_client, client):
        """修改昵称/用户名：成功、唯一性冲突、格式校验"""
        # 改昵称
        r1 = auth_client.put("/api/auth/profile", json={"nickname": "新昵称"})
        assert r1.status_code == 200
        assert r1.json()["nickname"] == "新昵称"

        # 改用户名（唯一）
        r2 = auth_client.put("/api/auth/profile", json={"username": "newtester"})
        assert r2.status_code == 200
        assert r2.json()["username"] == "newtester"

        # 新用户名可正常登录
        login = client.post("/api/auth/login", json={"username": "newtester", "password": "secret123"})
        assert login.status_code == 200

        # 用户名冲突 → 409
        client.post("/api/auth/register", json={"username": "otheruser", "password": "pass1234"})
        conflict = auth_client.put("/api/auth/profile", json={"username": "otheruser"})
        assert conflict.status_code == 409

        # 格式校验 → 422
        bad = auth_client.put("/api/auth/profile", json={"username": "ab"})
        assert bad.status_code == 422

    def test_me_without_token_401(self, client):
        # HTTPBearer(auto_error) 缺 header 时返回 403（FastAPI 默认行为）
        assert client.get("/api/auth/me").status_code == 403

    def test_validation_error_unified_422(self, client):
        """参数校验失败统一 422 格式"""
        resp = client.post(
            "/api/auth/register",
            json={"username": "x", "password": "short"},  # 用户名 <3 位
        )
        assert resp.status_code == 422
        body = resp.json()
        assert body["detail"] == "请求参数校验失败"
        assert "errors" in body

    def test_login_rate_limited_429(self, client):
        """登录/注册按 IP 限流，超限返回 429"""
        # 先注册一个用户供登录尝试（register 与 login 同桶，占 1 次额度）
        client.post("/api/auth/register", json={"username": "ratelimit", "password": "pass1234"})
        # 再登录 9 次（累计 10 次，未超限；凭据错误返回 401）
        for _ in range(9):
            resp = client.post(
                "/api/auth/login",
                json={"username": "ratelimit", "password": "wrong-pass"},
            )
            assert resp.status_code == 401, f"第 {_+1} 次不应被限流: {resp.text}"
        # 第 11 次（累计） → 429
        blocked = client.post(
            "/api/auth/login",
            json={"username": "ratelimit", "password": "wrong-pass"},
        )
        assert blocked.status_code == 429
        assert "请求过于频繁" in blocked.json()["detail"]


# ============================================================
# 记录 CRUD
# ============================================================

class TestRecords:
    def test_crud_flow(self, auth_client, create_record):
        record_id, _ = create_record("加班到深夜，回家路上很安静。", title="加班的一天")

        # 列表
        lst = auth_client.get("/api/records")
        assert lst.status_code == 200
        assert any(r["id"] == record_id for r in lst.json())

        # 单条
        got = auth_client.get(f"/api/records/{record_id}")
        assert got.status_code == 200
        assert got.json()["content"] == "加班到深夜，回家路上很安静。"

        # 更新
        upd = auth_client.put(
            f"/api/records/{record_id}",
            json={"revision": got.json()["revision"], "content": "改过的内容，依然很长。"},
        )
        assert upd.status_code == 200
        assert upd.json()["content"] == "改过的内容，依然很长。"

        # 删除（物理删除）
        assert auth_client.delete(f"/api/records/{record_id}").status_code == 204
        assert auth_client.get(f"/api/records/{record_id}").status_code == 404

    def test_delete_cascades_guidance_and_echo(self, auth_client, create_record, db_session):
        """删除记录：级联清理思考引导与回响（无孤儿残留）"""
        record_id, _ = create_record("加班到深夜，回家路上很安静，但内心有一种平静。")
        user = db_session.query(User).filter(User.username == "tester").first()
        assert user is not None
        db_session.add(ThinkGuidance(
            id="tg-del-1", record_id=record_id, user_id=user.id,
            questions=[], insight_summary=None, harness_score=0.0, status="pending",
        ))
        db_session.add(Echo(
            id="echo-del-1", record_id=record_id, user_id=user.id,
            related_record_ids=[], echo_content="回响", history_snippets=[],
            thinker_quote=None, harness_score=0.0,
        ))
        db_session.commit()

        assert auth_client.delete(f"/api/records/{record_id}").status_code == 204

        # 记录与关联数据全部物理删除
        assert db_session.query(Record).filter(Record.id == record_id).first() is None
        assert db_session.query(ThinkGuidance).filter(ThinkGuidance.record_id == record_id).first() is None
        assert db_session.query(Echo).filter(Echo.record_id == record_id).first() is None

    def test_other_user_record_404(self, auth_client, create_record, client):
        record_id, _ = create_record("别人的记录内容，长度足够。")
        # 注册第二个用户，无法访问第一个用户的记录
        client.post("/api/auth/register", json={"username": "other", "password": "pass1234"})
        token = client.post("/api/auth/login", json={"username": "other", "password": "pass1234"}).json()["access_token"]
        resp = client.get(f"/api/records/{record_id}", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 404

    def test_neighbors_prev_next(self, auth_client, create_record):
        """相邻记录：时间倒序下 prev=更旧、next=更新；边界为 None"""
        ids = []
        for i in range(3):
            rid, _ = create_record(f"邻居记录第{i+1}条，内容足够长。", record_date=f"2026-07-0{i+1}")
            ids.append(rid)

        # 时间倒序：ids[2](07-03) 最新 → ids[1](07-02) → ids[0](07-01) 最旧
        # 中间记录（ids[1]）：prev=更旧(ids[0])、next=更新(ids[2])
        mid = auth_client.get(f"/api/records/{ids[1]}/neighbors")
        assert mid.status_code == 200
        body = mid.json()
        assert body["prev"]["id"] == ids[0]
        assert body["next"]["id"] == ids[2]

        # 最新记录（ids[2]）：next 为 None
        newest = auth_client.get(f"/api/records/{ids[2]}/neighbors")
        assert newest.json()["prev"]["id"] == ids[1]
        assert newest.json()["next"] is None

        # 最旧记录（ids[0]）：prev 为 None
        oldest = auth_client.get(f"/api/records/{ids[0]}/neighbors")
        assert oldest.json()["prev"] is None
        assert oldest.json()["next"]["id"] == ids[1]

    def test_pagination_limit_offset(self, auth_client, create_record):
        """分页：limit/offset 生效且返回 X-Total-Count；不传 limit 保持全量（兼容）"""
        for i in range(5):
            create_record(f"第{i+1}条记录内容，足够长。", record_date=f"2026-08-0{i+1}")

        # 分页：每页 2 条
        page1 = auth_client.get("/api/records?limit=2&offset=0")
        assert page1.status_code == 200
        assert len(page1.json()) == 2
        assert page1.headers.get("X-Total-Count") == "5"

        # 第二页：跳过前 2 条
        page2 = auth_client.get("/api/records?limit=2&offset=2")
        assert len(page2.json()) == 2
        assert page2.headers.get("X-Total-Count") == "5"
        # 与第一页无重复
        ids1 = {r["id"] for r in page1.json()}
        ids2 = {r["id"] for r in page2.json()}
        assert ids1.isdisjoint(ids2)

        # 越界偏移：返回空列表
        beyond = auth_client.get("/api/records?limit=2&offset=99")
        assert beyond.json() == []

        # 不传 limit：全量返回（旧客户端兼容）
        all_records = auth_client.get("/api/records")
        assert len(all_records.json()) == 5
        assert "X-Total-Count" not in all_records.headers

        # 分页 + 搜索组合
        filtered = auth_client.get("/api/records?search=第3条&limit=1&offset=0")
        assert len(filtered.json()) == 1
        assert filtered.headers.get("X-Total-Count") == "1"


# ============================================================
# think-guidance 主流程（AI mock）
# ============================================================

V3_GOOD_JSON = (
    '{"main_question": {"text": "加班到深夜让你疲惫，但那份平静是从哪里来的？", "style": "explore"}, '
    '"extended_questions": [], "focus_topic": "加班与平静", "reasoning": "smoke"}'
)
FOLLOW_UP_JSON = '{"content": {"text": "你说的平静，具体是在哪个瞬间出现的？"}}'
SUMMARIZE_JSON = (
    '{"content": {"mirror": "你看见了加班带来的疲惫与平静并存。", '
    '"blind_spot": "你很少提起白天发生的具体事情。", '
    '"thread": "你过去也多次在深夜记录。", "thinker_echo": null}}'
)


class TestThinkGuidanceFlow:
    def test_generate_answer_followup_summarize(self, auth_client, create_record, monkeypatch):
        async def fake_ai(messages, **kwargs):
            return V3_GOOD_JSON, 0
        monkeypatch.setattr("routers.ai.call_ai_with_retry", fake_ai)

        record_id, _ = create_record("加班到深夜，回家路上很安静，但内心有一种平静。")

        # 生成思考引导（AI mock → 正常解析入库）
        resp = auth_client.post("/api/ai/generate-questions", json={"record_id": record_id})
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["status"] == "pending"
        assert len(data["questions"]) == 1
        assert "加班" in data["questions"][0]["text"]
        assert data["harness_score"] == pytest.approx(1.0)
        guidance_id = data["id"]

        # 回答第一个问题
        ans = auth_client.post(
            f"/api/think-guidance/{guidance_id}/answer",
            json={"question_index": 0, "answer": "平静来自深夜的独处。"},
        )
        assert ans.status_code == 200
        assert ans.json()["status"] == "answered"
        assert ans.json()["questions"][0]["answer"] == "平静来自深夜的独处。"

        # 追问（单问句校验）
        async def fake_follow_up(messages, **kwargs):
            return FOLLOW_UP_JSON, 0
        monkeypatch.setattr("routers.ai.call_ai_with_retry", fake_follow_up)

        fu = auth_client.post(
            "/api/ai/analyze-answer",
            json={"guidance_id": guidance_id, "action": "follow_up"},
        )
        assert fu.status_code == 200, fu.text
        assert fu.json()["action"] == "follow_up"
        assert fu.json()["content"] == "你说的平静，具体是在哪个瞬间出现的？"

        # 洞察总结
        async def fake_summarize(messages, **kwargs):
            return SUMMARIZE_JSON, 0
        monkeypatch.setattr("routers.ai.call_ai_with_retry", fake_summarize)

        sm = auth_client.post(
            "/api/ai/analyze-answer",
            json={"guidance_id": guidance_id, "action": "summarize"},
        )
        assert sm.status_code == 200, sm.text
        content = sm.json()["content"]
        assert content["mirror"].startswith("你看见了加班")
        assert content["blind_spot"]
        assert content["thread"]

        # 状态流转核对
        detail = auth_client.get(f"/api/think-guidance/{guidance_id}")
        assert detail.json()["status"] == "summarized"

    def test_guidance_not_found_404(self, auth_client):
        resp = auth_client.post(
            "/api/ai/analyze-answer",
            json={"guidance_id": "no-such-id", "action": "follow_up"},
        )
        assert resp.status_code == 404

    def test_generate_ai_failure_falls_back(self, auth_client, create_record, monkeypatch):
        async def fake_ai(messages, **kwargs):
            return None, 2
        monkeypatch.setattr("routers.ai.call_ai_with_retry", fake_ai)

        record_id, _ = create_record("加班到深夜，回家路上很安静，但内心有一种平静。")
        resp = auth_client.post("/api/ai/generate-questions", json={"record_id": record_id})
        # AI 失败 → 兜底问题仍可用（记录正常生成）
        assert resp.status_code == 200, resp.text
        assert resp.json()["questions"][0]["text"]


# ============================================================
# AI 未配置：端点返回 503 明确错误而非静默兜底
# ============================================================

class TestAINotConfigured:
    def test_generate_questions_503_without_key(self, auth_client, create_record, monkeypatch):
        import ai.client as ai_client
        # 强制密钥为空 → 真实调用链抛 AINotConfiguredError → 503（不静默兑底）
        monkeypatch.setattr(ai_client, "AI_API_KEY", "")

        record_id, _ = create_record("加班到深夜，回家路上很安静，但内心有一种平静。")
        resp = auth_client.post("/api/ai/generate-questions", json={"record_id": record_id})
        assert resp.status_code == 503
        assert "AI_API_KEY" in resp.json()["detail"]
