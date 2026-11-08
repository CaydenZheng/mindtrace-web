"""Stage B: fixed evaluations, source authenticity and publication boundaries."""
import asyncio
import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from ai.grounding import reflection_issues
from ai.prompts.registry import get_latest, get_version, fill_template
from ai.retrieval import rank_records, excerpt, source_parts
from evaluate_retrieval import evaluate, baseline_rank
from models.echo import Echo
from models.record import Record
from models.think_guidance import ThinkGuidance
from models.ai_evaluation import AIEvaluation
from routers.ai import analyze_answer_v3, AnalyzeAnswerRequestV3
from routers.echo import generate_echo, get_echo, _match_related_records
from routers.profile import _refresh_profile_logic
from routers.think_guidance import get_guidance
from test_review_regressions import sessions, echo_sessions

QUALITY_CASES = json.loads((Path(__file__).parent / "fixtures/reflection_quality.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", QUALITY_CASES, ids=lambda c: c["id"])
def test_explicit_quality_rules(case):
    assert reflection_issues(case["output"], case["sources"]) == case["expected"]


def test_verified_self_description_is_not_a_model_overclaim():
    assert reflection_issues('你写了“你总是让我失望”，当时是什么感受？', ['他说你总是让我失望']) == []
    assert reflection_issues('你写了“加班让我疲惫我想休息”。', ['加班让我疲惫', '我想休息']) == ['unsupported_quote']


@pytest.mark.parametrize("split", ["development", "holdout"])
def test_fixed_retrieval_evaluation(split):
    result = evaluate(rank_records, split)
    assert result["recall_at_8"] >= .9
    assert result["candidate_precision"] >= .9
    assert result["negative_query_false_positive_rate"] == 0
    assert result["recall_at_8"] > evaluate(baseline_rank, split)["recall_at_8"]


def test_excerpts_are_contiguous_and_can_reach_tail():
    text = '今天吃了午饭。' * 100 + '忙到深夜，没有时间休息。'
    found = excerpt(text, '加班之后的感受')
    assert found in text and '忙到深夜' in found
    assert all(part in text for part in source_parts(text))
    unpunctuated = '流水日记' * 400 + '忙到深夜十分疲惫'
    found = excerpt(unpunctuated, '加班')
    assert found in unpunctuated and '忙到深夜' in found and len(found) <= 240


@pytest.mark.parametrize("name,latest,old", [
    ("echo", "2.0", ["1.0"]),
    ("profile_update", "3.0", ["1.0", "2.0"]),
    ("analyze_answer", "3.1", ["3.0"]),
])
def test_prompt_versions_render_and_preserve_archives(name, latest, old):
    template = get_latest(name)
    assert template.version == latest
    for version in old:
        assert get_version(name, version)
    values = {key: '人工材料' for key in template.variables}
    if 'mode' in values:
        values['mode'] = 'summarize'
    rendered = fill_template(name, values)
    assert rendered.template_version == latest
    assert '{{' not in str(rendered.messages)


def test_retrieval_uses_body_without_keywords_or_profile(sessions):
    a, _, user, _ = sessions
    current = a.get(Record, 'r1')
    current.content = '求职一直没有回音。'
    a.get(Record, 'r2').content = '最近投简历，还在等回复。'
    a.get(Record, 'r3').content = '数据库备份完成。'
    a.commit()
    assert [r.id for r in _match_related_records(current, [], a, user.id, {'mental_model': {'core_themes': ['数据库']}})] == ['r2']


@pytest.mark.parametrize('reverse', [False, True])
def test_live_smoke_regression_generic_titles_and_request_homonyms(sessions, reverse):
    a, _, user, _ = sessions
    texts = [
        '我写了一个拒绝网络请求的程序，日志里没有报错。今天只是记录技术进展。',
        '周末同事请求帮忙，我拒绝了，想留时间休息。这一次拒绝后很轻松，我不认为自己总是害怕说不。',
    ]
    if reverse:
        texts.reverse()
    current = a.get(Record, 'r1')
    current.content, current.title = texts[0], '人工冒烟记录1'
    history = a.get(Record, 'r2')
    history.content, history.title = texts[1], '人工冒烟记录2'
    a.get(Record, 'r3').content = '买了苹果和香蕉。'
    a.commit()
    assert _match_related_records(current, ['拒绝请求'], a, user.id) == []


def test_generated_and_legacy_sources_are_owned_live_and_exact(echo_sessions, monkeypatch):
    a, _, user, _ = echo_sessions

    async def provider(*args, **kwargs):
        return json.dumps({'connection': '两次都谈到了加班与休息。', 'selected_indices': [1],
                           'history_snippets': [{'date': '1900-01-01', 'excerpt': '虚构的历史原话'}],
                           'thinker_echo': {'thinker': '虚构作者', 'quote': '未经核验的名言'}}), 0

    monkeypatch.setattr('routers.echo.call_ai_with_retry', provider)
    result = asyncio.run(generate_echo('r1', a, user))
    saved = a.get(Echo, result.id)
    assert saved.thinker_quote is None and result.thinker_quote is None
    assert result.history_snippets == saved.history_snippets
    source = result.history_snippets[0]
    assert source['record_id'] == 'r2' and source['date'] == '2026-08-02'
    assert source['verified'] and source['excerpt'] in a.get(Record, 'r2').content
    # Malformed legacy ownership/deletion references and fabricated excerpts.
    a.add(Record(id='foreign', user_id='other-user', content='他人的秘密'))
    a.add(Record(id='deleted', user_id=user.id, content='已删除的秘密', is_deleted=True))
    saved.related_record_ids = ['r2', 'foreign', 'deleted', 'missing']
    saved.history_snippets = [{'record_id': 'r2', 'excerpt': '伪造摘录', 'verified': True}]
    saved.thinker_quote = {'thinker': '旧作者', 'quote': '旧名言'}
    a.commit()
    legacy = get_echo(saved.id, a, user)
    assert legacy.related_record_ids == ['r2']
    assert legacy.history_snippets[0]['excerpt'] in a.get(Record, 'r2').content
    assert legacy.thinker_quote is None


@pytest.mark.parametrize('text', ['你总是害怕别人的评价。', '你写过“从来没有人理解我”。'])
@pytest.mark.parametrize('kind', ['summarize', 'follow_up', 'profile', 'echo'])
def test_reject_overclaims_and_invented_quotes_preserves_data(echo_sessions, monkeypatch, text, kind):
    a, _, user, _ = echo_sessions
    old_memory = user.memory
    guidance = a.get(ThinkGuidance, 'g')
    guidance.insight_summary = {'mirror': '原有总结'}
    a.commit()

    async def provider(*args, **kwargs):
        outputs = {'summarize': {'content': {'mirror': text}}, 'follow_up': {'content': {'text': text}},
                   'profile': {'trait_description': text, 'mental_model': None},
                   'echo': {'connection': text, 'selected_indices': [1]}}
        return json.dumps(outputs[kind], ensure_ascii=False), 0

    module = 'ai' if kind in ('summarize', 'follow_up') else kind
    monkeypatch.setattr(f'routers.{module}.call_ai_with_retry', provider)
    if kind == 'profile':
        work = _refresh_profile_logic(a, user)
    elif kind == 'echo':
        work = generate_echo('r1', a, user)
    else:
        work = analyze_answer_v3(AnalyzeAnswerRequestV3(guidance_id='g', action=kind), a, user)
    with pytest.raises(HTTPException) as error:
        asyncio.run(work)
    assert error.value.status_code == 502
    a.expire_all()
    assert user.memory == old_memory
    assert a.get(ThinkGuidance, 'g').insight_summary == {'mirror': '原有总结'}
    assert a.query(Echo).count() == 0
    details = json.loads(a.query(AIEvaluation).one().details_json)
    assert details['checks'] and details['semantic_quality_verified'] is False
    assert text not in str(details)


def test_summary_uses_only_record_and_answers_and_suppresses_legacy_quote(sessions, monkeypatch):
    a, _, user, _ = sessions
    a.get(Record, 'r2').content = '无关的历史内容绝不应进入总结'
    a.commit()

    async def provider(messages, **kwargs):
        prompt = str(messages)
        assert '无关的历史内容' not in prompt and '旧画像' not in messages[-1]['content']
        assert '我希望安心休息' in prompt
        return json.dumps({'content': {'mirror': '这次你提到休息。', 'thinker_echo': {'thinker': '作者', 'quote': '伪引文'}}}), 0

    monkeypatch.setattr('routers.ai.call_ai_with_retry', provider)
    result = asyncio.run(analyze_answer_v3(AnalyzeAnswerRequestV3(guidance_id='g', action='summarize'), a, user))
    assert result['content']['thinker_echo'] is None
    guidance = a.get(ThinkGuidance, 'g')
    guidance.insight_summary = {'mirror': '旧总结', 'thinker_echo': {'thinker': '旧作者'}}
    a.commit()
    assert get_guidance('g', a, user).insight_summary['thinker_echo'] is None
    assert guidance.insight_summary['thinker_echo'] == {'thinker': '旧作者'}


def test_ai_question_and_old_profile_are_not_quote_evidence(sessions, monkeypatch):
    a, _, user, _ = sessions

    async def provider(*args, **kwargs):
        return '{"content":{"mirror":"你说过“第一个问题？”。"}}', 0

    monkeypatch.setattr('routers.ai.call_ai_with_retry', provider)
    with pytest.raises(HTTPException) as error:
        asyncio.run(analyze_answer_v3(AnalyzeAnswerRequestV3(guidance_id='g', action='summarize'), a, user))
    assert error.value.status_code == 502


@pytest.mark.parametrize('indices', [[0], [3], [1, -1]])
def test_invalid_echo_selection_never_publishes(echo_sessions, monkeypatch, indices):
    a, _, user, _ = echo_sessions

    async def provider(*args, **kwargs):
        return json.dumps({'connection': '两次都谈到加班。', 'selected_indices': indices}), 0

    monkeypatch.setattr('routers.echo.call_ai_with_retry', provider)
    with pytest.raises(HTTPException) as error:
        asyncio.run(generate_echo('r1', a, user))
    assert error.value.status_code == 502
    assert a.query(Echo).count() == 0


def test_unselected_candidate_cannot_supply_quoted_evidence(echo_sessions, monkeypatch):
    a, _, user, _ = echo_sessions
    a.get(Record, 'r3').content = '加班之后我想去看海。'
    a.commit()

    async def provider(*args, **kwargs):
        return '{"connection":"你写了“我想去看海”，它意味着什么？","selected_indices":[1]}', 0

    monkeypatch.setattr('routers.echo.call_ai_with_retry', provider)
    with pytest.raises(HTTPException) as error:
        asyncio.run(generate_echo('r1', a, user))
    assert error.value.status_code == 502
    assert a.query(Echo).count() == 0


def test_profile_old_memory_is_not_quote_evidence(sessions, monkeypatch):
    a, _, user, _ = sessions
    old = user.memory

    async def provider(*args, **kwargs):
        return '{"trait_description":"你提到“旧画像”。","mental_model":null}', 0

    monkeypatch.setattr('routers.profile.call_ai_with_retry', provider)
    with pytest.raises(HTTPException) as error:
        asyncio.run(_refresh_profile_logic(a, user))
    assert error.value.status_code == 502
    assert user.memory == old
