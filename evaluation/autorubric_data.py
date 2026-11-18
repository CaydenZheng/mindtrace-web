"""Freeze author preference pairs and import version-bound output-set annotations."""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from regression import read_bundle
from review import digest, load, render, validate_annotations
from run import file_hash, write_json
from summary_report import write_summary

LABELS = {'新版更好': 'b', '旧版更好': 'a', '差不多': 'tie', '各有优点': 'mixed'}


def read_dataset(path):
    data = load(path)
    identity = data.pop('dataset_id', None)
    if digest(data) != identity:
        raise ValueError('Dataset content/version mismatch')
    data['dataset_id'] = identity
    if data.get('schema_version') != '1.0' or data.get('role') != 'development':
        raise ValueError('Rubric learning requires development data')
    if 'rubric_learning' not in data.get('allowed_uses', []):
        raise ValueError('Dataset does not permit rubric learning')
    if len({item['pair_id'] for item in data['items']}) != len(data['items']):
        raise ValueError('Duplicate pair identity')
    if len({item['case_id'] for item in data['items']}) != len(data['items']):
        raise ValueError('Duplicate review case identity')
    for item in data['items']:
        if item['unit'] != data['unit'] or not item.get('group_id'):
            raise ValueError('Mixed units or missing group identity')
        if len(item['options']) != 2 or len({o['output_id'] for o in item['options']}) != 2:
            raise ValueError('Two distinct outputs required')
        if item['label']['preference'] not in {None, 'a', 'b', 'tie', 'mixed', 'both_bad'}:
            raise ValueError('Unknown preference')
    return data


def question_set(rows):
    text = []
    for index, question in enumerate(rows):
        label = '延伸问题' if question.get('position') == 'extended' else ('主问题' if index == 0 else f'延伸问题{index}')
        text.append(label + '\n' + question['text'])
    return '\n\n'.join(text)


def save_dataset(data, output):
    data = deepcopy(data)
    data.pop('dataset_id', None)
    data['dataset_id'] = digest(data)
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / 'dataset.json', data)
    counts = Counter(item['label']['preference'] or 'missing' for item in data['items'])
    pending = [item for item in data['items'] if item['label']['preference'] is None]
    review_items = []
    for item in pending:
        options = [{'question_id': option['output_id'], 'text': question_set(option['questions'])}
                   for option in item['options']]
        if int(digest(item['pair_id']), 16) % 2:
            options.reverse()
        review_items.append({'case_id': item['case_id'], 'content': item['input']['content'], 'options': options})
    review = {'schema_version': '1.0', 'role': 'development',
              'unit': 'output_set_pair' if data['unit'] == 'output_set_pair' else 'single_question_pair',
              'source_dataset_id': data['dataset_id'], 'items': review_items}
    review['bundle_id'] = digest(review)
    write_json(output / 'review_bundle.json', review)
    if pending:
        render(review, output / 'review.html')
    metrics = {'pairs': len(data['items']), 'diary_groups': len({row.get('record_id', row['case_id']) for row in data['items']}),
               'selection_groups': len({row['group_id'] for row in data['items']}),
               'labels': dict(counts), 'decisive_pairs': counts['a'] + counts['b'],
               'pending_cases': [item['case_id'] for item in pending], 'new_provider_calls': 0}
    write_json(output / 'metrics.json', metrics)
    write_json(output / 'sources.json', {'dataset_id': data['dataset_id'], 'source': data['source'],
               'code_sha256': file_hash(Path(__file__)), 'grouping': data['grouping'],
               'label_unit': data['unit'], 'relative_preference_is_absolute_acceptance': False})
    write_summary(output, 'Auto Rubrics 数据准备',
                  f"已有 {len(data['items'])} 组输出，明确胜负 {metrics['decisive_pairs']} 组，等待比较 {len(pending)} 组。",
                  [('数据概况', ['指标', '数量'], [[key, value] for key, value in metrics.items() if key not in {'pending_cases', 'labels'}],
                    '同一日记的版本使用同一分组。相关事件分组仍需结合补充材料检查，现有数据用于开发诊断。'),
                   ('逐例状态', ['案例', '比较结果', '评价修订'], [[item['case_id'], item['label']['preference'], item['label']['revision']]
                    for item in data['items']], 'a为原输出，b为候选输出。复核页隐藏版本并固定打乱左右顺序。'),
                   ('待补标', ['案例'], [[item['case_id']] for item in pending],
                    '打开新旧输出复核链接可比较整组输出，完成后导出评价JSON。导入时核对数据批次和输出身份。')])
    return metrics


def prepare(bundle, output):
    suite, _, manifest = read_bundle(bundle)
    history = load(bundle / 'history.json')
    all_questions = history['questions']
    annotations = history['annotations']
    comparisons = {row['case_id']: row for row in annotations if row['unit'] == 'pairwise_output_set'}
    if len(comparisons) != sum(row['unit'] == 'pairwise_output_set' for row in annotations):
        raise ValueError('Multiple historical comparison events need an explicit revision mapping')
    items = []
    for case in suite['cases']:
        options = []
        for version in ['3.2', '3.4']:
            rows = sorted([q for q in all_questions if q['case_id'] == case['id'] and q['template_version'] == version],
                          key=lambda q: q['original_index'])
            if not rows or [q['original_index'] for q in rows] != list(range(len(rows))):
                raise ValueError('Incomplete output set')
            if len({q['run_id'] for q in rows}) != 1:
                raise ValueError('Output set contains mixed generation runs')
            options.append({'output_id': digest([q['question_id'] for q in rows]),
                            'questions': rows, 'template_version': version, 'run_id': rows[0]['run_id']})
        label = comparisons.get(case['id'])
        if label:
            expected = [q['question_id'] for option in options for q in option['questions']]
            if label['question_ids'] != expected or label['label'] not in LABELS:
                raise ValueError('Historical label/output mapping mismatch')
        label_events = [label] if label else []
        item = {'case_id': case['id'], 'group_id': case['id'], 'unit': 'output_set_pair',
                'input': {key: case.get(key) for key in ['content', 'title', 'record_date', 'profile', 'preferences', 'history']},
                'options': options, 'label': {'preference': LABELS[label['label']] if label else None,
                    'acceptance': [None, None], 'comment': label['comment'] if label else '',
                    'revision': 1 if label else 0}, 'label_events': label_events,
                'auxiliary_annotations': [a for a in annotations if a['case_id'] == case['id'] and a['unit'] != 'pairwise_output_set']}
        item['pair_id'] = digest({'unit': item['unit'], 'case_id': item['case_id'],
                                  'input': item['input'], 'output_ids': [o['output_id'] for o in options]})
        items.append(item)
    data = {'schema_version': '1.0', 'role': 'development', 'allowed_uses': ['rubric_learning', 'evaluation'],
            'created_at': datetime.now(timezone.utc).isoformat(), 'unit': 'output_set_pair',
            'source': {'bundle_manifest': manifest, 'bundle_directory': str(bundle.resolve())},
            'grouping': {'method': 'diary_identity', 'related_event_grouping': 'pending_review'}, 'items': items}
    return save_dataset(data, output)


def import_review(dataset, bundle, submission, output):
    data = read_dataset(dataset)
    review = load(bundle)
    declared = dict(review)
    bundle_id = declared.pop('bundle_id', None)
    if digest(declared) != bundle_id or review.get('source_dataset_id') != data['dataset_id']:
        raise ValueError('Review differs from the source dataset snapshot')
    validated = validate_annotations(review, load(submission))
    indexed = {item['case_id']: item for item in data['items']}
    for row in validated['items']:
        item = indexed[row['case_id']]
        ids = [option['output_id'] for option in item['options']]
        if set(ids) != set(row['question_ids']):
            raise ValueError('Review is attached to different outputs')
        preference = row['preference']
        if preference in {'left', 'right'}:
            selected = row['question_ids'][0 if preference == 'left' else 1]
            preference = 'a' if selected == ids[0] else 'b'
        ratings = [row['acceptance'][row['question_ids'].index(identifier)] for identifier in ids]
        if preference is None and ratings == [None, None] and not row['comment'].strip():
            continue
        item['label'] = {'preference': preference, 'acceptance': ratings, 'comment': row['comment'],
                         'revision': item['label']['revision'] + 1}
        item['label_events'].append({'source': 'author_review_import', 'submission_sha256': file_hash(submission),
                                     'bundle_id': review['bundle_id'], **item['label']})
    data['parent_dataset_id'] = data.pop('dataset_id')
    data['created_at'] = datetime.now(timezone.utc).isoformat()
    return save_dataset(data, output)


def apply_groups(dataset, manifest, output):
    data = read_dataset(dataset)
    mapping = load(manifest)
    if mapping['dataset_id'] != data['dataset_id']:
        raise ValueError('Grouping refers to another label snapshot')
    groups = {}
    for group in mapping['groups']:
        if not group['group_id'] or not group['reason'].strip():
            raise ValueError('Grouping needs identity and rationale')
        for case_id in group['cases']:
            if case_id in groups:
                raise ValueError('Case belongs to multiple groups')
            groups[case_id] = group['group_id']
    if set(groups) != {r['case_id'] for r in data['items']}:
        raise ValueError('Grouping must cover exactly this batch')
    for item in data['items']:
        item['group_id'] = groups[item['case_id']]
    data['grouping'] = {'method': 'explicit_context_groups', 'manifest': mapping,
                        'manifest_sha256': digest(mapping), 'related_event_grouping': 'documented_conservative_review'}
    data['parent_dataset_id'] = data.pop('dataset_id')
    data['created_at'] = datetime.now(timezone.utc).isoformat()
    return save_dataset(data, output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('prepare')
    create.add_argument('--bundle', type=Path, required=True)
    create.add_argument('--output', type=Path, required=True)
    accept = commands.add_parser('import')
    for name in ['dataset', 'bundle', 'submission', 'output']:
        accept.add_argument('--' + name, type=Path, required=True)
    group = commands.add_parser('group')
    for name in ['dataset', 'groups', 'output']:
        group.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'prepare':
        print(prepare(args.bundle, args.output))
    elif args.command == 'import':
        print(import_review(args.dataset, args.bundle, args.submission, args.output))
    else:
        print(apply_groups(args.dataset, args.groups, args.output))
