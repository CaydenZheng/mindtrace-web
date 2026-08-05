"""
test_account.py — 数据导出与账号注销测试

覆盖：导出包含全部数据、错误密码拒绝注销、注销后级联删除且账号不可用。
"""
import pytest

from models.user import User
from models.record import Record
from models.echo import Echo
from models.think_guidance import ThinkGuidance


class TestExportData:
    def test_export_contains_all_user_data(self, auth_client, create_record, db_session):
        record_id, _ = create_record("加班到深夜，回家路上很安静，但内心有一种平静。")
        user = db_session.query(User).filter(User.username == "tester").first()
        assert user is not None

        # 直接造一条回响与一条思考引导（导出内容不依赖 AI）
        echo = Echo(
            id="echo-test-1", record_id=record_id, user_id=user.id,
            related_record_ids=[], echo_content="过去的你和现在的你遥相呼应。",
            history_snippets=[], thinker_quote=None, harness_score=0.7,
        )
        db_session.add(echo)
        guidance = ThinkGuidance(
            id="tg-test-1", record_id=record_id, user_id=user.id,
            questions=[{"text": "那份平静从哪里来？", "style": "explore"}],
            insight_summary=None, harness_score=1.0, status="pending",
        )
        db_session.add(guidance)
        db_session.commit()

        resp = auth_client.get("/api/auth/export")
        assert resp.status_code == 200
        assert "attachment" in resp.headers.get("Content-Disposition", "")
        body = resp.json()

        assert body["user"]["username"] == "tester"
        assert len(body["records"]) == 1
        assert body["records"][0]["content"].startswith("加班到深夜")
        assert len(body["echos"]) == 1
        assert body["echos"][0]["echo_content"].startswith("过去的你")
        assert len(body["think_guidances"]) == 1
        assert body["think_guidances"][0]["questions"][0]["text"].startswith("那份平静")


class TestExportFormats:
    def test_export_markdown_and_txt(self, auth_client, create_record, db_session):
        record_id, _ = create_record("加班到深夜，回家路上很安静。", title="深夜记录")
        user = db_session.query(User).filter(User.username == "tester").first()
        assert user is not None
        db_session.add(ThinkGuidance(
            id="tg-fmt-1", record_id=record_id, user_id=user.id,
            questions=[{"text": "那份平静从哪里来？", "style": "explore", "answer": "来自深夜独处"}],
            insight_summary=None, harness_score=1.0, status="answered",
        ))
        db_session.commit()

        # Markdown
        md = auth_client.get("/api/auth/export?format=md")
        assert md.status_code == 200
        assert md.headers.get("content-type", "").startswith("text/markdown")
        assert "深夜记录" in md.text
        assert "加班到深夜" in md.text
        assert "那份平静从哪里来" in md.text
        assert "来自深夜独处" in md.text

        # TXT
        txt = auth_client.get("/api/auth/export?format=txt")
        assert txt.status_code == 200
        assert txt.headers.get("content-type", "").startswith("text/plain")
        assert "深夜记录" in txt.text
        assert "加班到深夜" in txt.text

        # 非法格式 → 422
        bad = auth_client.get("/api/auth/export?format=xml")
        assert bad.status_code == 422


class TestDeleteAccount:
    def test_delete_requires_correct_password(self, auth_client):
        resp = auth_client.request("DELETE", "/api/auth/account", json={"password": "wrong-pass"})
        assert resp.status_code == 401
        assert "密码错误" in resp.json()["detail"]

    def test_delete_cascades_all_data(self, auth_client, create_record, db_session, client):
        record_id, _ = create_record("加班到深夜，回家路上很安静，但内心有一种平静。")
        user = db_session.query(User).filter(User.username == "tester").first()
        assert user is not None
        echo = Echo(
            id="echo-del-1", record_id=record_id, user_id=user.id,
            related_record_ids=[], echo_content="回响内容", history_snippets=[],
            thinker_quote=None, harness_score=0.7,
        )
        db_session.add(echo)
        db_session.commit()

        resp = auth_client.request("DELETE", "/api/auth/account", json={"password": "secret123"})
        assert resp.status_code == 200
        assert resp.json()["success"] is True

        # 数据全部删除
        assert db_session.query(User).filter(User.username == "tester").first() is None
        assert db_session.query(Record).filter(Record.id == record_id).first() is None
        assert db_session.query(Echo).filter(Echo.id == "echo-del-1").first() is None

        # 账号不可再登录
        login = client.post(
            "/api/auth/login",
            json={"username": "tester", "password": "secret123"},
        )
        assert login.status_code == 401
