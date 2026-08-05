"""
test_profile_prompt.py — 用户画像 prompt（profile_update）golden 测试

覆盖：v2.0 为当前主力、v1.0 仍可取（回滚能力）、variables 三同步、
Jinja2 渲染无缺失变量、输出 JSON 结构声明与路由解析一致
"""
from ai.prompts.registry import get_latest, get_version, fill_template


class TestProfilePromptVersion:
    def test_latest_is_v2(self):
        t = get_latest("profile_update")
        assert t is not None
        assert t.version == "2.0"

    def test_v1_kept_for_rollback(self):
        t = get_version("profile_update", "1.0")
        assert t is not None
        assert t.name == "profile_update"

    def test_variables_match_router_call(self):
        """模板声明的变量 = routers/profile.py fill_template 传参（三同步）"""
        t = get_latest("profile_update")
        assert t.variables == ["recentRecords", "existingProfile", "toneInstruction"]

    def test_output_format_unchanged(self):
        """输出 JSON 结构不变，路由解析（trait_description + mental_model）无需改动"""
        t = get_latest("profile_update")
        assert "trait_description" in t.system
        assert "mental_model" in t.system
        for key in ("core_themes", "typical_patterns", "growth_edges", "recurring_tensions"):
            assert key in t.system


class TestProfilePromptRender:
    def test_fill_template_renders_all_variables(self):
        filled = fill_template("profile_update", {
            "recentRecords": "[2026-07-29]\n测试记录内容",
            "existingProfile": "当前画像：测试",
            "toneInstruction": "语气温柔",
        })
        assert filled is not None
        assert filled.template_version == "2.0"
        system = filled.messages[0]["content"]
        user = filled.messages[1]["content"]
        # 变量已插值
        assert "测试记录内容" in user
        assert "测试" in user
        assert "语气温柔" in system
        # 条件区块按变量渲染
        assert "{{recentRecords}}" not in user

    def test_fill_template_without_optional_vars(self):
        """可选变量缺失时条件区块不渲染，不抛异常"""
        filled = fill_template("profile_update", {
            "recentRecords": "仅一条记录",
        })
        assert filled is not None
        user = filled.messages[1]["content"]
        assert "existing_profile" not in user
        system = filled.messages[0]["content"]
        assert "语气偏好" not in system
