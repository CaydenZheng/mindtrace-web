"""Stage C: input rejection is atomic, paged search is stable, exports keep summaries."""
from datetime import datetime, date, timezone

import pytest

from models.record import Record
from models.user import User
from models.echo import Echo
from models.think_guidance import ThinkGuidance


INVALID_FIELDS = [
    {"content": ""}, {"content": " \t\n"}, {"content": "\u3000"}, {"content": None},
    {"record_date": "2026-02-29"}, {"record_date": "2024-02-30"},
    {"record_date": "2026-13-01"}, {"record_date": "2026-00-01"},
    {"record_date": "0000-01-01"}, {"record_date": "20261108"},
    {"record_date": "2026-1-08"}, {"record_date": "2026-11-08T12:00:00"},
    {"record_date": " 2026-11-08"}, {"record_date": "２０２６-１１-０８"},
    {"record_date": None}, {"title": "长" * 201},
]


@pytest.mark.parametrize('fields', INVALID_FIELDS)
@pytest.mark.parametrize('action', ['create', 'update'])
def test_invalid_writes_preserve_record_and_derived_data(auth_client, create_record, db_session, fields, action):
    rid, original = create_record('保留这条原始正文', record_date='2024-02-29')
    user = db_session.query(User).one()
    baseline = user.data_revision
    db_session.add(ThinkGuidance(id='keep-guidance', user_id=user.id, record_id=rid,
                                questions=[], insight_summary={'mirror': '保留总结'}))
    db_session.add(Echo(id='keep-echo', user_id=user.id, record_id=rid, echo_content='保留回响'))
    db_session.commit()
    if action == 'create':
        response = auth_client.post('/api/records', json={'content': '新正文', **fields})
    else:
        response = auth_client.put(f'/api/records/{rid}?clear_guidance=true', json={'revision': 0, **fields})
    assert response.status_code == 422, response.text
    db_session.expire_all()
    assert db_session.query(Record).count() == 1
    record = db_session.get(Record, rid)
    assert (record.content, record.record_date, record.revision) == (original['content'], '2024-02-29', 0)
    assert user.data_revision == baseline
    assert db_session.get(ThinkGuidance, 'keep-guidance').insight_summary == {'mirror': '保留总结'}
    assert db_session.get(Echo, 'keep-echo').echo_content == '保留回响'


def test_defaults_valid_dates_and_original_whitespace(auth_client, db_session):
    content = '  第一行\n\n第二行  \n'
    for fields in ({}, {'record_date': ''}, {'record_date': '2024-02-29'}):
        response = auth_client.post('/api/records', json={'content': content, **fields})
        assert response.status_code == 201, response.text
        body = response.json()
        assert body['content'] == content
        assert body['record_date'] == (fields.get('record_date') or date.today().isoformat())
    rid = body['id']
    assert auth_client.put(f'/api/records/{rid}', json={'revision': 0, 'record_date': ''}).status_code == 422
    changed = auth_client.put(f'/api/records/{rid}', json={'revision': 0, 'title': '只改标题'})
    assert changed.status_code == 200
    assert changed.json()['record_date'] == '2024-02-29'
    assert changed.json()['content'] == content
    updated = auth_client.put(f'/api/records/{rid}', json={'revision': 1, 'content': content + '尾行', 'record_date': '2028-02-29'})
    assert updated.status_code == 200
    assert updated.json()['content'] == content + '尾行'


def test_search_pagination_is_stable_scoped_and_literal(auth_client, db_session):
    user = db_session.query(User).one()
    stamp = datetime(2026, 11, 8, tzinfo=timezone.utc)
    db_session.add(User(id='other', username='other', hashed_password='unused'))
    for i in range(45):
        db_session.add(Record(id=f'page-{i:02}', user_id=user.id, content=f'人工匹配内容 {i}',
                              record_date='2020-01-01', created_at=stamp))
    db_session.add_all([
        Record(id='foreign', user_id='other', content='人工匹配内容'),
        Record(id='deleted', user_id=user.id, content='人工匹配内容', is_deleted=True),
        Record(id='percent', user_id=user.id, content='进度到 100%'),
        Record(id='underscore', user_id=user.id, content='变量 foo_bar'),
    ])
    db_session.commit()
    ids = []
    for offset, count in [(0, 20), (20, 20), (40, 5), (60, 0)]:
        response = auth_client.get('/api/records', params={'search': '人工匹配', 'limit': 20, 'offset': offset})
        assert response.status_code == 200
        assert response.headers['X-Total-Count'] == '45'
        assert len(response.json()) == count
        ids.extend(row['id'] for row in response.json())
    assert ids == [f'page-{i:02}' for i in reversed(range(45))]
    for query, expected in [('%', 'percent'), ('_', 'underscore')]:
        response = auth_client.get('/api/records', params={'search': query, 'limit': 20})
        assert [r['id'] for r in response.json()] == [expected]
        assert response.headers['X-Total-Count'] == '1'
    assert auth_client.get('/api/records', params={'record_date': '2026-02-29'}).status_code == 422
