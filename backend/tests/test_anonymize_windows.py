"""B1: capture actual outbound messages, including partially cut private words."""
import asyncio
import json

import pytest

from ai.anonymize import PLACEHOLDER
from ai.grounding import reflection_issues
from ai.retrieval import excerpt, source_parts
from models.record import Record
from routers.ai import AnalyzeAnswerRequestV3, analyze_answer_v3
from routers.echo import generate_echo
from routers.profile import _refresh_profile_logic
from test_review_regressions import sessions


MARKERS = [
    ('REVIEW_PRIVATE_IDENTIFIER_XYZ', 'REVIEW_PRIVATE_IDENTIFIER_XYZ'),
    ('Review_Private_Identifier_Xyz', 'rEVIEW_pRIVATE_iDENTIFIER_xYZ'),
    ('龘靐齉爩麤鱻', '龘靐齉爩麤鱻'),
]


def crossing_text(kind, side, marker):
    """Place a word across an actual old window boundary, not a mocked slice."""
    cut = min(10, len(marker) // 2)
    if kind == 'history':
        chars = list('甲' * 700)
        if side == 'end':
            chars[:2] = '加班'
            start = 240 - cut
        else:
            # Equal-score matching windows begin at 120 and 240: earliest wins.
            chars[280:282] = '加班'
            start = 120 - cut
        chars[start:start + len(marker)] = marker
        text = ''.join(chars)
        old_window = excerpt(text, '加班')
    else:
        budget = 600 if kind == 'profile' else 6000
        chars = list('甲' * (budget + 1000))
        chars[:2] = '加班'
        boundary = budget // 2 if side == 'end' else len(chars) - budget // 2
        start = boundary - cut
        chars[start:start + len(marker)] = marker
        text = ''.join(chars)
        old_window = source_parts(text, budget)[0 if side == 'end' else -1]
    fragment = marker[:cut] if side == 'end' else marker[cut:]
    assert fragment in old_window and marker not in old_window
    return text, fragment


@pytest.mark.parametrize('kind', ['history', 'profile', 'follow_up', 'summarize', 'echo_current'])
@pytest.mark.parametrize('side', ['start', 'end'])
@pytest.mark.parametrize('configured,emitted', MARKERS)
def test_final_messages_never_contain_sensitive_boundary_fragments(
    sessions, monkeypatch, kind, side, configured, emitted,
):
    a, _, user, _ = sessions
    original, fragment = crossing_text(kind, side, emitted)
    user.preferences = {'anonymize': True, 'sensitive_words': [configured]}
    record_id = 'r2' if kind == 'history' else 'r1'
    a.get(Record, record_id).content = original
    if kind == 'history':
        a.get(Record, 'r1').content = '今天又加班了。'
    # Avoid keyword extraction, so assertions target the reflection call itself.
    a.get(Record, 'r1').keywords = ['加班']
    a.commit()
    captured, evidence = [], []

    async def provider(messages, **kwargs):
        captured.append('\n'.join(m['content'] for m in messages))
        if kind in ('history', 'echo_current'):
            return '{"connection":"两次记录都谈到加班。","selected_indices":[1]}', 0
        if kind == 'profile':
            return '{"trait_description":"这些记录提到加班。","mental_model":null}', 0
        if kind == 'follow_up':
            return '{"content":{"text":"你希望的休息是什么样的？"}}', 0
        return '{"content":{"mirror":"这次记录提到加班。"}}', 0

    def check(value, sources):
        evidence.extend(sources)
        return reflection_issues(value, sources)

    module = 'echo' if kind in ('history', 'echo_current') else ('profile' if kind == 'profile' else 'ai')
    monkeypatch.setattr(f'routers.{module}.call_ai_with_retry', provider)
    monkeypatch.setattr(f'routers.{module}.reflection_issues', check)
    if module == 'echo':
        result = asyncio.run(generate_echo('r1', a, user))
        assert result.history_snippets
        for source in result.history_snippets:
            assert source['verified'] and source['excerpt'] in a.get(Record, source['record_id']).content
    elif module == 'profile':
        asyncio.run(_refresh_profile_logic(a, user))
    else:
        asyncio.run(analyze_answer_v3(AnalyzeAnswerRequestV3(guidance_id='g', action=kind), a, user))
    assert len(captured) == 1
    outbound = captured[0]
    # The incomplete prefix/suffix is the bug; checking only the whole word misses it.
    assert emitted.casefold() not in outbound.casefold()
    assert fragment.casefold() not in outbound.casefold()
    assert evidence and all(part in outbound for part in evidence)
    a.expire_all()
    assert a.get(Record, record_id).content == original


@pytest.mark.parametrize('enabled', [True, False])
@pytest.mark.parametrize('kind', ['profile', 'summarize', 'follow_up', 'echo_current', 'history'])
def test_multiple_sensitive_words_and_disabled_preference(sessions, monkeypatch, enabled, kind):
    a, _, user, _ = sessions
    budget = 600 if kind == 'profile' else 6000
    left, right = 'REVIEW_PRIVATE_IDENTIFIER_XYZ', '龘靐齉爩麤鱻'
    if kind == 'history':
        chars = list('甲' * 700)
        chars[280:282] = '加班'
        head, tail = 110, 357  # The original excerpt is [120:360].
        fragments = (left[10:], right[:3])
    else:
        chars = list('甲' * (budget + 1000))
        chars[:2] = '加班'
        head, tail = budget // 2 - 10, len(chars) - budget // 2 - 3
        fragments = (left[:10], right[3:])
    chars[head:head + len(left)] = left
    chars[tail:tail + len(right)] = right
    original = ''.join(chars)
    user.preferences = {'anonymize': enabled, 'sensitive_words': [left, right]}
    record_id = 'r2' if kind == 'history' else 'r1'
    a.get(Record, record_id).content = original
    if kind == 'history':
        a.get(Record, 'r1').content = '今天又加班了。'
    a.get(Record, 'r1').keywords = ['加班']
    a.commit()
    captured = []

    async def provider(messages, **kwargs):
        captured.append('\n'.join(m['content'] for m in messages))
        if kind == 'profile':
            return '{"trait_description":"这些记录提到加班。","mental_model":null}', 0
        if kind in ('echo_current', 'history'):
            return '{"connection":"两次记录都谈到加班。","selected_indices":[1]}', 0
        if kind == 'follow_up':
            return '{"content":{"text":"加班后的感受是什么？"}}', 0
        return '{"content":{"mirror":"这次记录提到加班。"}}', 0

    module = 'profile' if kind == 'profile' else ('echo' if kind in ('echo_current', 'history') else 'ai')
    monkeypatch.setattr(f'routers.{module}.call_ai_with_retry', provider)
    if module == 'profile':
        asyncio.run(_refresh_profile_logic(a, user))
    elif module == 'echo':
        asyncio.run(generate_echo('r1', a, user))
    else:
        asyncio.run(analyze_answer_v3(AnalyzeAnswerRequestV3(guidance_id='g', action=kind), a, user))
    for fragment in fragments:
        assert (fragment in captured[0]) is not enabled
    assert a.get(Record, record_id).content == original


@pytest.mark.parametrize('enabled', [True, False])
def test_history_quote_matches_sent_window_while_display_keeps_original(sessions, monkeypatch, enabled):
    a, _, user, _ = sessions
    marker = 'REVIEW_PRIVATE_IDENTIFIER_XYZ'
    original = '加班' + '甲' * 228 + marker + '边界后仍可核对的原文' + '乙' * 300
    user.preferences = {'anonymize': enabled, 'sensitive_words': [marker, '额外敏感标记']}
    a.get(Record, 'r1').content = '今天又加班了。'
    a.get(Record, 'r1').keywords = ['加班']
    a.get(Record, 'r2').content = original
    a.get(Record, 'r3').content = '午饭吃了水果。'
    a.commit()
    captured = []

    async def provider(messages, **kwargs):
        text = messages[-1]['content']
        captured.append(text)
        section = text.split('<related_records>', 1)[1].split('</related_records>', 1)[0].strip()
        sent = section.split('\n', 1)[1]
        # A valid quote from the actual sent window must survive grounding.
        # Redaction moves the end past the old partial-word boundary.
        quote = sent[-18:]
        return json.dumps({'connection': f'你写到“{quote}”，当时是什么感受？', 'selected_indices': [1]}, ensure_ascii=False), 0

    monkeypatch.setattr('routers.echo.call_ai_with_retry', provider)
    result = asyncio.run(generate_echo('r1', a, user))
    assert (marker[:10] in captured[0]) is not enabled
    if enabled:
        assert PLACEHOLDER in captured[0] and '边界后' in captured[0]
    source = result.history_snippets[0]
    assert source['record_id'] == 'r2' and source['date'] == '2026-08-02'
    assert source['excerpt'] == excerpt(original, '加班')
    assert marker[:10] in source['excerpt']  # Authorized display remains raw.
    a.expire_all()
    assert a.get(Record, 'r2').content == original
