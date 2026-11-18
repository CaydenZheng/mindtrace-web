"""Single-output binary judging and matched presentation diagnostics.

No rule learning or admission. Reuse binary validation to keep evidence and
applicability semantics identical across one- and two-output presentation.
"""
from copy import deepcopy
from collections import Counter
import random

from autorubric_binary import JUDGE_INSTRUCTION as BINARY_INSTRUCTION, require_binary, validate_binary
from autorubric_select import seal, verify
from review import digest


def _single_instruction():
    text = BINARY_INSTRUCTION
    changes = [
        ('按每条rules对左、右完整输出分别判断。', '按每条rules对output完整输出判断。'),
        ('{"assessments":[{"rule_index":0,"left":{...},"right":{...}}]}',
         '{"assessments":[{"rule_index":0,"output":{...}}]}'),
        ('每侧恰好包含：', 'output判断恰好包含：'),
        ('对应侧输出', 'output输出'),
        ('一侧包含多个问题时逐个检查：任一明确违反则该侧fail；',
         'output包含多个问题时逐个检查：任一明确违反则fail；'),
        ('程序会据两侧结果计算，双方相同允许没有区分力。',
         '程序会保存该输出的单项判断。'),
    ]
    for old, new in changes:
        if text.count(old) != 1:
            raise ValueError('Binary instruction changed; review single-output adaptation')
        text = text.replace(old, new)
    return text


SINGLE_INSTRUCTION = _single_instruction()


def validate_single(task, value):
    if not isinstance(value, dict) or set(value) != {'assessments'} or not isinstance(value['assessments'], list):
        raise ValueError('Single response must contain only assessments')
    assessments = []
    for item in value['assessments']:
        if not isinstance(item, dict) or set(item) != {'rule_index', 'output'}:
            raise ValueError('Single assessment must contain rule_index and output')
        assessments.append({'rule_index': item['rule_index'], 'left': item['output'], 'right': item['output']})
    # Internal validation adapter only: duplicated output is never sent to a model
    # and never creates two measured decisions.
    payload = task['payload']
    binary_task = {'payload': {'rules': payload['rules'], 'input': payload['input'],
                               'left': payload['output'], 'right': payload['output']}}
    validate_binary(binary_task, {'assessments': assessments})
    return value


def dry_single(task):
    return {'assessments': [{'rule_index': i, 'output': {
        'applicability': 'uncertain', 'verdict': 'insufficient_evidence',
        'source_quote': '', 'output_quote': '', 'reason': '离线替身，不构成质量判断'}}
        for i in range(len(task['payload']['rules']))]}


def layout_plan(parent, material, pair_ids, repetitions=3, seed=20261118):
    from autorubric_jobs import check_plan, job
    check_plan(parent)
    if (parent.get('dataset_id') != digest(material)
            or parent.get('stage') != 'rulecard_diagnostic'
            or parent.get('protocol') != 'binary' or material.get('pending_author') is not False):
        raise ValueError('Requires frozen, resolved rule-card development material')
    if type(repetitions) is not int or repetitions < 2 or not pair_ids or len(set(pair_ids)) != len(pair_ids):
        raise ValueError('Need distinct pairs and repeated trials')
    pairs = {p['pair_id']: p for p in material['pairs']}
    if not set(pair_ids) <= set(pairs):
        raise ValueError('Unknown pair')
    tasks = []
    for pair_id in pair_ids:
        p = pairs[pair_id]
        original = [t for t in parent['jobs'] if t['pair_id'] == pair_id]
        if not original or any(t['kind'] != 'judge_binary' for t in original):
            raise ValueError('Pair has no binary control')
        controls = {}
        for order in ('ab', 'ba'):
            selected = [t for t in original if t['order'] == order]
            if not selected or len({t['job_id'] for t in selected}) != 1:
                raise ValueError('Control changed across repeats')
            controls[order] = selected[0]
            payload = selected[0]['payload']
            if (payload['input']['content'] != p['input'] or payload['left'] != p[order[0]]
                    or payload['right'] != p[order[1]] or len(payload['rules']) != 1):
                raise ValueError('Source pair does not match control')
            require_binary(payload['rules'][0])
        ab, ba = deepcopy(controls['ab']['payload']), deepcopy(controls['ba']['payload'])
        ab.pop('left'); ab.pop('right'); ba.pop('left'); ba.pop('right')
        if ab != ba or controls['ab']['parameters'] != controls['ba']['parameters']:
            raise ValueError('Controls differ beyond presentation order')
        for repeat in range(repetitions):
            for order in ('ab', 'ba'):
                control = controls[order]
                t = {k: deepcopy(control[k]) for k in ('kind', 'system', 'payload', 'parameters', 'job_id')}
                tasks.append({**t, 'task_id': digest([t['job_id'], pair_id, 'paired', order, repeat]),
                    'pair_id': pair_id, 'rule_id': p['rule_id'], 'arm': 'paired', 'order': order,
                    'original_side': None, 'repeat': repeat, 'group_id': p['group']})
            for side in ('a', 'b'):
                payload = {**deepcopy(ab), 'output': p[side]}
                params = controls['ab']['parameters']
                t = job('judge_single_binary', payload, model=params['model'], max_tokens=params['max_tokens'])
                if t['parameters'] != params:
                    raise ValueError('Single and paired model settings differ')
                tasks.append({**t, 'task_id': digest([t['job_id'], pair_id, 'single', side, repeat]),
                    'pair_id': pair_id, 'rule_id': p['rule_id'], 'arm': 'single', 'order': None,
                    'original_side': side, 'repeat': repeat, 'group_id': p['group']})
    random.Random(seed).shuffle(tasks)
    return seal({'schema_version': '1.0', 'stage': 'layout_diagnostic', 'role': 'development',
        'allowed_uses': ['rubric_learning'], 'dataset_id': digest(material),
        'parent_plan_id': parent['plan_id'], 'rulecards_id': parent['rulecards_id'],
        'jobs': tasks, 'task_count': len(tasks), 'suggested_attempt_cap': len(tasks) + 6,
        'maximum_output_tokens_per_attempt': max(t['parameters']['max_tokens'] for t in tasks),
        'invalid_result_policy': 'retain', 'repetitions': repetitions, 'pair_ids': pair_ids,
        'labels_in_prompt': False, 'examples_in_prompt': False, 'independent_test': False,
        'execution_order_seed': seed, 'purpose': 'presentation_protocol_diagnostic',
        'interpretation': 'paired reuses exact old prompt; single changes only presentation/output schema wording, not rules'}, 'plan_id')


def layout_report(plan, rows, material):
    from autorubric_jobs import check_plan, validate_result
    check_plan(plan)
    if plan.get('stage') != 'layout_diagnostic' or plan['dataset_id'] != digest(material):
        raise ValueError('Wrong plan or material')
    tasks = {t['task_id']: t for t in plan['jobs']}
    pairs = {p['pair_id']: p for p in material['pairs']}
    found = {}
    for row in rows:
        verify(row, 'result_id')
        key = row['task_key']
        if key in found or key not in tasks or row['plan_id'] != plan['plan_id']:
            raise ValueError('Duplicate, foreign, or mismatched row')
        if row['mode'] not in {'dry', 'live'} or row['status'] not in {'valid', 'invalid_result'}:
            raise ValueError('Unknown execution state')
        if row['status'] == 'valid':
            import json
            validate_result(tasks[key], json.dumps(row['value']))
        found[key] = row
    modes = {r['mode'] for r in rows}
    if len(modes) > 1:
        raise ValueError('Do not mix dry and live results')
    details = []
    for task_id, t in tasks.items():
        row = found.get(task_id)
        sides = [('output', t['original_side'])] if t['arm'] == 'single' else list(zip(('left', 'right'), t['order']))
        for display, original in sides:
            evidence = row['value']['assessments'][0][display] if row and row['status'] == 'valid' else None
            pred = ('missing' if row is None else 'invalid' if row['status'] != 'valid' else
                evidence['verdict'] if evidence['applicability'] == 'applies' else evidence['applicability'])
            details.append({'task_id': task_id, 'pair_id': t['pair_id'], 'rule_id': t['rule_id'],
                'arm': t['arm'], 'order': t['order'], 'original_side': original, 'repeat': t['repeat'],
                'expected': pairs[t['pair_id']]['targets'][original], 'prediction': pred,
                'evidence': evidence, 'trace_id': row.get('trace_id') if row else None})
    cells = []
    for pair in plan['pair_ids']:
        for side in ('a', 'b'):
            for arm in ('single', 'paired'):
                selected = [d for d in details if (d['pair_id'], d['original_side'], d['arm']) == (pair, side, arm)]
                cells.append({'pair_id': pair, 'original_side': side, 'arm': arm,
                    'scheduled_judgments': len(selected), 'predictions': dict(Counter(d['prediction'] for d in selected)),
                    'matches': sum(d['prediction'] == d['expected'] for d in selected),
                    'all_correct': all(d['prediction'] == d['expected'] for d in selected),
                    'all_determinate': all(d['prediction'] in {'pass', 'fail'} for d in selected)})
    return {'plan_id': plan['plan_id'], 'mode': next(iter(modes), 'no_results'),
        'quality_claim': False, 'independent_test': False, 'details': details, 'cells': cells,
        'note': '3 single judgments vs 6 paired judgments per question in the planned probe; compare each question, not raw totals. Conflicts retained.'}
