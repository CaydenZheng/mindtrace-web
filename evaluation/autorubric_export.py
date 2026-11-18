"""Read-only, allowlisted product feedback export for single-question learning.

Requires a development manifest. Missing historical inputs and feedback that may
add facts are quarantined, never reconstructed from the current diary body.
"""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from autorubric_data import save_dataset
from review import digest, load
from run import write_json


def normalize(guidances, events, manifest):
    events = sorted(events, key=lambda e: (e['created_at'], e['id']))
    snapshots = {g['id']: g.get('generation_snapshot') for g in guidances}
    latest_rating = {}
    for event in sorted(events, key=lambda e: (e['created_at'], e['id'])):
        rating = (event.get('request') or {}).get('rating')
        if rating in {'accepted', 'rejected'}:
            latest_rating[event['source_question']['id']] = rating
    items, quarantined = [], []
    for event in events:
        if event['action'] != 'regenerate' or event['status'] != 'succeeded':
            continue
        a, b = event['source_question'], event['result_question']
        inputs = [snapshots.get(q.get('generation_id')) for q in [a, b]]
        reason = None
        if any(not s for s in inputs):
            reason = 'missing_generation_snapshot'
        elif any(q['id'] not in s['output_ids'] or not any(
                o['id'] == q['id'] and o['text'] == q['text'] for o in s['outputs']) for q, s in zip([a, b], inputs)):
            reason = 'output_snapshot_mismatch'
        elif inputs[0]['record_revision'] != inputs[1]['record_revision'] or inputs[0]['content'] != inputs[1]['content']:
            reason = 'diary_changed_between_generations'
        elif event['request'].get('comment', '').strip() and event['id'] not in manifest.get('reviewed_feedback_context_ids', []):
            reason = 'feedback_comment_requires_new_fact_review'
        if reason:
            quarantined.append({'event_id': event['id'], 'reason': reason})
            continue
        record_id = event['record_id']
        options = [{'output_id': q['id'], 'generation_id': q['generation_id'],
                    'questions': [{'question_id': q['id'], 'text': q['text'],
                                   'position': 'main' if event['question_index'] == 0 else 'extended'}]}
                   for q in [a, b]]
        preference = {None: None, 'old': 'a', 'new': 'b', 'tie': 'tie', 'both_bad': 'both_bad'}[event['comparison']]
        item = {'pair_id': digest(['single_question', record_id, a['id'], b['id']]), 'case_id': event['id'],
                'group_id': manifest.get('event_groups', {}).get(record_id, record_id), 'record_id': record_id, 'unit': 'single_question',
                'input': {'content': inputs[0]['content'], 'question_position': event['question_index']},
                'options': options, 'generation_input_snapshots': inputs,
                'input_comparability': 'same_diary_feedback_conditioned_regeneration',
                'feedback_may_add_information': bool(event['request'].get('comment', '').strip()),
                'label': {'preference': preference, 'acceptance': [latest_rating.get(q['id']) for q in [a, b]],
                          'comment': event['request'].get('comment', ''), 'revision': event['revision']},
                'label_events': [{'source': 'product_feedback', 'event_id': event['id'],
                                  'history': event['comparison_history']}], 'auxiliary_annotations': []}
        items.append(item)
    # Identical output pairs can have multiple events; use latest revision event while retaining audit trail.
    unique = {}
    for row in items:
        previous = unique.get(row['pair_id'])
        if previous:
            row['label_events'] = previous['label_events'] + row['label_events']
        unique[row['pair_id']] = row
    return list(unique.values()), quarantined


def export(database, manifest, output):
    if manifest.get('role') != 'development' or 'rubric_learning' not in manifest.get('allowed_uses', []):
        raise ValueError('Explicit development-use manifest required')
    ids = manifest.get('record_ids')
    if not isinstance(ids, list) or not ids or len(set(ids)) != len(ids):
        raise ValueError('Explicit nonempty record allowlist required')
    user_id = manifest['user_id']
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        guidances, events = [], []
        for record_id in ids:
            if not db.execute('SELECT id FROM records WHERE id=? AND user_id=? AND is_deleted=0', (record_id, user_id)).fetchone():
                raise ValueError('Manifest includes missing/deleted/foreign record')
            for row in db.execute('SELECT id,generation_snapshot FROM think_guidances WHERE record_id=? AND user_id=?', (record_id, user_id)):
                guidances.append({'id': row['id'], 'generation_snapshot': json.loads(row['generation_snapshot']) if row['generation_snapshot'] else None})
            for row in db.execute('SELECT * FROM guidance_feedback_events WHERE record_id=? AND user_id=? ORDER BY created_at,id', (record_id, user_id)):
                item = dict(row)
                for key in ['request', 'source_question', 'result_question', 'comparison_history', 'metrics']:
                    item[key] = json.loads(item[key]) if item[key] else None
                events.append(item)
    items, quarantine = normalize(guidances, sorted(events, key=lambda e: (e['created_at'], e['id'])), manifest)
    data = {'schema_version': '1.0', 'role': 'development', 'unit': 'single_question',
            'allowed_uses': ['rubric_learning', 'evaluation'], 'items': items,
            'created_at': datetime.now(timezone.utc).isoformat(),
            'source': {'manifest': manifest, 'manifest_sha256': digest(manifest), 'database': str(database.resolve()),
                       'events_sha256': digest(events)},
            'grouping': {'method': 'record_identity_with_explicit_event_groups',
                         'related_event_grouping': 'manifest_declared'}}
    metrics = save_dataset(data, output)
    write_json(output / 'quarantine.json', {'items': quarantine, 'reasons': dict(Counter(r['reason'] for r in quarantine))})
    write_json(output / 'source_events.json', events)
    return {**metrics, 'quarantined': len(quarantine)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(export(args.database, load(args.manifest), args.output))
