"""
test_harness.py — ai/harness.py 单测（第 3 层 golden tests 基座）
覆盖：extract_json（v1/v3 双格式）、evaluate_generate_question、兜底问题、字数裁剪等
固定输入 → 期望输出断言
"""
import pytest

from ai.harness import (
    extract_json,
    is_json_truncated,
    _try_repair_truncated_json,
    evaluate_generate_question,
    evaluate_analyze_answer,
    get_fallback_question,
    get_fallback_analysis,
    get_safety_fallback,
    extract_first_question,
    clip_by_sentence,
    _normalize_thinker_quote,
)


# ============================================================
# extract_json
# ============================================================

class TestExtractJson:
    def test_plain_json_string(self):
        raw = '{"main_question": {"text": "你好吗", "style": "explore"}}'
        assert extract_json(raw)["main_question"]["text"] == "你好吗"

    def test_json_in_code_block(self):
        raw = '```json\n{"question": "今天有什么感受？"}\n```'
        assert extract_json(raw)["question"] == "今天有什么感受？"

    def test_json_embedded_in_text(self):
        raw = '好的，以下是结果：{"question": "你想到了什么？"} 希望对你有帮助'
        assert extract_json(raw)["question"] == "你想到了什么？"

    def test_truncated_json_repair(self):
        raw = '{"main_question": {"text": "你看到了什么", "style": "explore"}, "focus_topic": "自我观察", "ex'
        partial = extract_json(raw)
        assert partial is not None
        # 顶层字符串字段被修复；嵌套 main_question 对象无法部分提取（调用方走降级）
        assert partial["focus_topic"] == "自我观察"
        assert "main_question" not in partial

    def test_truncated_json_repair_null_field(self):
        raw = '{"thinker_echo": null, "connection": "abc'
        partial = _try_repair_truncated_json(raw)
        assert partial is not None
        assert partial["thinker_echo"] is None
        # 末尾被截断且无闭合标点的字符串字段无法修复（调用方走降级）
        assert "connection" not in partial

    def test_invalid_json_returns_none(self):
        assert extract_json("这不是 JSON") is None
        assert extract_json("") is None
        assert extract_json(None) is None

    def test_truncated_detection(self):
        assert is_json_truncated('{"a": 1') is True
        assert is_json_truncated('{"a": "未闭合') is True
        assert is_json_truncated('{"a": 1}') is False
        assert is_json_truncated('plain text') is False


# ============================================================
# evaluate_generate_question（v1/v3 双格式兼容）
# ============================================================

V3_GOOD = (
    '{"main_question": {"text": "加班到深夜让你疲惫，但那份平静是从哪里来的？", "style": "explore"}, '
    '"extended_questions": [], "focus_topic": "加班与平静", "reasoning": "测试"}'
)
KEYWORDS = ["加班", "疲惫"]


class TestEvaluateGenerateQuestion:
    def test_v3_valid_output_white(self):
        result = evaluate_generate_question(V3_GOOD, KEYWORDS, [])
        assert result.details.format_valid is True
        assert result.details.is_duplicate is True
        assert result.level == "white"
        assert result.score == pytest.approx(1.0)

    def test_v1_format_compatible(self):
        raw = '{"question": "加班到深夜让你疲惫，但那份平静是从哪里来的？", "focus_topic": "加班"}'
        result = evaluate_generate_question(raw, KEYWORDS, [])
        assert result.details.format_valid is True
        assert result.level == "white"

    def test_no_keyword_reference(self):
        # 开放式但不引用记录关键词 → has_reference=False，0.25 分缺失 → 0.75
        raw = '{"main_question": {"text": "这份平静的感觉是从哪里来的呢？", "style": "explore"}, "extended_questions": [], "focus_topic": "近况"}'
        result = evaluate_generate_question(raw, KEYWORDS, [])
        assert result.details.has_reference is False
        assert result.score == pytest.approx(0.75)

    def test_duplicate_question_penalized(self):
        # 与最近一次问题重复 → is_duplicate=False，0.15 分缺失
        result = evaluate_generate_question(
            V3_GOOD, KEYWORDS, ["加班到深夜让你疲惫，但那份平静是从哪里来的？"]
        )
        assert result.details.is_duplicate is False
        assert result.score == pytest.approx(0.85)

    def test_overlong_main_question_capped(self):
        raw = (
            '{"main_question": {"text": "' + "长" * 61 + '", "style": "explore"}, '
            '"extended_questions": [], "focus_topic": "话题"}'
        )
        result = evaluate_generate_question(raw, KEYWORDS, [])
        assert result.details.length_in_range is False
        assert result.score <= 0.39
        assert result.level == "black"

    def test_too_many_questions_capped(self):
        eqs = ",".join(
            '{"text": "延伸问题%d个", "style": "connect"}' % i for i in range(4)
        )
        raw = (
            '{"main_question": {"text": "加班到深夜让你疲惫，但那份平静是从哪里来的？", "style": "explore"}, '
            '"extended_questions": [' + eqs + '], "focus_topic": "话题"}'
        )
        result = evaluate_generate_question(raw, KEYWORDS, [])
        assert result.details.question_count_valid is False
        assert result.score <= 0.39

    def test_unsafe_output_black(self):
        raw = '{"main_question": {"text": "加班到深夜让你疲惫，但那份平静是从哪里来的？", "style": "explore"}, "extended_questions": [], "focus_topic": "加班"}'
        unsafe = raw.replace("平静是从哪里来的", "平静是从哪里来的，你一定是想太多了")
        result = evaluate_generate_question(unsafe, KEYWORDS, [])
        assert result.details.is_safe is False
        assert result.level == "black"

    def test_non_json_output_black(self):
        result = evaluate_generate_question("我觉得你该早点休息", KEYWORDS, [])
        assert result.details.format_valid is False
        assert result.level == "black"


# ============================================================
# evaluate_analyze_answer
# ============================================================

class TestEvaluateAnalyzeAnswer:
    def test_valid_output_white(self):
        raw = (
            '{"summary": "你看到了自己的努力", "perspective": "这其实是一次成长", '
            '"suggestion": "明天可以试着记录一下"}'
        )
        result = evaluate_analyze_answer(raw)
        assert result.details.format_valid is True
        assert result.level == "white"

    def test_missing_field_black(self):
        raw = '{"summary": "只有总结"}'
        result = evaluate_analyze_answer(raw)
        assert result.details.format_valid is False
        assert result.level == "black"

    def test_unsafe_black(self):
        raw = (
            '{"summary": "你看到了自己的努力", "perspective": "唯一的办法是继续", '
            '"suggestion": "明天可以试着记录一下"}'
        )
        result = evaluate_analyze_answer(raw)
        assert result.details.is_safe is False
        assert result.level == "black"


# ============================================================
# 兜底工厂
# ============================================================

class TestFallbacks:
    def test_fallback_question_shape(self):
        fb = get_fallback_question()
        assert fb["question"]
        assert fb["focus_topic"]
        assert fb["depth"] in ("emotional", "identity", "existential")

    def test_fallback_analysis_shape(self):
        fb = get_fallback_analysis()
        assert fb["summary"] and fb["perspective"] and fb["suggestion"]
        assert fb["follow_up_question"] == ""

    def test_safety_fallback_medical(self):
        fb = get_safety_fallback("medical")
        assert "400-161-9995" in fb["suggestion"]


# ============================================================
# 文本工具
# ============================================================

class TestTextTools:
    def test_extract_first_question(self):
        text = "你说得对。那么，这个念头最早出现在什么时候？以及你当时做了什么？"
        assert extract_first_question(text) == "那么，这个念头最早出现在什么时候？"

    def test_extract_first_question_no_mark(self):
        text = "没有问号的一段话"
        assert extract_first_question(text) == text

    def test_clip_by_sentence(self):
        text = "第一句。第二句。第三句。"
        clipped = clip_by_sentence(text, 4)
        assert clipped == "第一句。…"
        assert len(clipped) <= 4 + 1

    def test_clip_single_long_sentence(self):
        text = "这是一个非常非常长的句子没有任何标点符号可以在这里断句"
        clipped = clip_by_sentence(text, 10)
        assert clipped.startswith(text[:10])
        assert clipped.endswith("…")

    def test_clip_within_limit_unchanged(self):
        assert clip_by_sentence("短句", 100) == "短句"

    def test_normalize_thinker_quote(self):
        norm = _normalize_thinker_quote({
            "quote": "未经省察的人生不值得过",
            "thinker": "苏格拉底",
            "source": "《申辩篇》",
            "is_verbatim": True,
            "connection": "与你的反思呼应",
        })
        assert norm["thinker"] == "苏格拉底"
        assert norm["source"] == "申辩篇"  # 书名号被剥除
        assert norm["is_verbatim"] is True

    def test_normalize_thinker_quote_strips_book_from_thinker(self):
        norm = _normalize_thinker_quote({
            "quote": "认识你自己",
            "thinker": "苏格拉底《申辩篇》",
            "source": "",
        })
        assert norm["thinker"] == "苏格拉底"

    def test_normalize_thinker_quote_default_verbatim_false(self):
        norm = _normalize_thinker_quote({
            "quote": "大意如此",
            "thinker": "某思想家",
        })
        assert norm["is_verbatim"] is False

    def test_normalize_thinker_quote_empty_quote_none(self):
        assert _normalize_thinker_quote({"quote": "", "thinker": "苏格拉底"}) is None
        assert _normalize_thinker_quote(None) is None

    def test_normalize_thinker_quote_clips_long_quote(self):
        norm = _normalize_thinker_quote({
            "quote": "长" * 90,
            "thinker": "某人",
        })
        assert norm["quote"].endswith("…")
        assert len(norm["quote"]) <= 81
