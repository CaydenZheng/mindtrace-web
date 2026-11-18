"""Source checks and controlled protocol diagnostics; never promotes rules."""
from collections import Counter
from copy import deepcopy
import json

from autorubric_data import question_set
from autorubric_jobs import (check_plan, job, matrix_plan, plan, result_decision, validate_result)
from autorubric_binary import derive, require_binary
from autorubric_diagnostic_protocols import derive_premise
from autorubric_response_compat import derive_with_notes
from autorubric_protocol import TASK_CONTEXT
from autorubric_select import check_pool, seal, verify
from review import digest


def checked_rows(frozen, matrix):
    check_plan(frozen)
    verify(matrix, 'matrix_id')
    if any(matrix.get(key) != frozen.get(key) for key in
           ('plan_id', 'dataset_id', 'split_id', 'pool_id', 'scope', 'protocol', 'repetitions')):
        raise ValueError('Evidence is bound to another plan')
    expected = {(t['pair_id'], t['rule_id'], t['order'], t['repeat']): t for t in frozen['jobs']}
    found = {}
    for row in matrix['rows']:
        key = tuple(row[k] for k in ('pair_id', 'rule_id', 'order', 'repeat'))
        if key in found or key not in expected:
            raise ValueError('Unexpected or duplicate evidence cell')
        task = expected[key]
        value = validate_result(task, json.dumps(row['evidence']))
        winner = result_decision(task, value)
        if task['kind'] == 'judge_binary' and row.get('derived') != derive(task, value):
            raise ValueError('Stored computed decision does not match evidence')
        if task['kind'] == 'judge_binary_premise' and row.get('derived') != derive_premise(task, value):
            raise ValueError('Stored premise decision does not match evidence')
        if task['kind'] == 'judge_binary_premise_notes_v2' and row.get('derived') != derive_with_notes(task, value):
            raise ValueError('Stored compatible premise decision does not match evidence')
        mapped = task['order'][0 if winner == 'left' else 1] if winner in {'left', 'right'} else winner
        if row['decision'] != mapped:
            raise ValueError('Normalized verdict disagrees with raw evidence')
        found[key] = row
    if set(found) != set(expected):
        raise ValueError('Incomplete evidence; cannot treat missing calls as abstentions')
    return found


def source_report(data, split, pool, matrix):
    protocol = matrix.get('protocol', 'v2')
    if protocol not in {'v2', 'binary'}:
        raise ValueError('Source evidence needs structured or binary side assessments')
    frozen = matrix_plan(data, split, pool, repetitions=matrix['repetitions'], protocol=protocol, scope='source')
    rows = checked_rows(frozen, matrix)
    items = {r['pair_id']: r for r in data['items']}
    reports = []
    for rule in pool['rules']:
        matching = [row for key, row in rows.items() if key[1] == rule['rule_id']]
        counts, applicable, violations, insufficient = Counter(), Counter(), Counter(), Counter()
        for row in matching:
            preference = items[row['pair_id']]['label']['preference']
            verdict = row['decision']
            counts['supports' if verdict == preference else 'reversed' if verdict in {'a', 'b'} else verdict] += 1
            assessment = row['evidence']['assessments'][0]
            for side, original in zip(('left', 'right'), row['order']):
                label = 'preferred' if original == preference else 'other'
                evidence = assessment[side]
                if evidence['applicability'] == 'applies':
                    if protocol == 'binary' and evidence['verdict'] == 'insufficient_evidence':
                        insufficient[label] += 1
                        continue
                    applicable[label] += 1
                    violations[label] += (evidence['verdict'] == 'fail' if protocol == 'binary' else evidence['violation'] > 0)
                elif evidence['applicability'] == 'uncertain':
                    insufficient[label] += 1
            if all(assessment[s]['applicability'] == 'applies' and
                   (assessment[s]['verdict'] == 'fail' if protocol == 'binary' else assessment[s]['violation'] > 0)
                   for s in ('left', 'right')):
                counts['shared_defect'] += 1
        conflicts = 0
        unstable = 0
        for pair in rule['source_pair_ids']:
            for repeat in range(matrix['repetitions']):
                conflicts += rows[pair, rule['rule_id'], 'ab', repeat]['decision'] != rows[pair, rule['rule_id'], 'ba', repeat]['decision']
            for order in ('ab', 'ba'):
                unstable += len({rows[pair, rule['rule_id'], order, r]['decision']
                                 for r in range(matrix['repetitions'])}) > 1
        if matrix['mode'] != 'live':
            status = 'offline_only'
        elif conflicts or unstable or counts['reversed']:
            status = 'needs_revision'
        elif counts['supports']:
            status = 'supports_preference'
        elif counts['shared_defect']:
            status = 'shared_defect_only'
        else:
            status = 'insufficient_evidence'
        reports.append({'rule_id': rule['rule_id'], 'source_pair_ids': rule['source_pair_ids'],
                        'diagnostic_status': status, 'judgments': len(matching), 'outcomes': dict(counts),
                        'order_conflicts': conflicts, 'unstable_order_sequences': unstable,
                        'violation_rates': {label: {'violations': violations[label], 'applicable': applicable[label],
                            'insufficient': insufficient[label], 'denominator': 'applicable_with_determinate_verdict',
                            'rate': violations[label] / applicable[label] if applicable[label] else None}
                            for label in ('preferred', 'other')}})
    return seal({'schema_version': '1.0', 'mode': matrix['mode'], 'status': 'candidate',
                 'dataset_id': data['dataset_id'], 'split_id': split['split_id'], 'pool_id': pool['pool_id'],
                 'matrix_id': matrix['matrix_id'], 'rules': reports,
                 'note': 'Diagnostic flags, not automatic admission. Shared defects can support constraints without ranking ability. '
                         'Literal quotes and score consistency do not prove semantic correctness.'}, 'source_report_id')


def revision_plan(data, split, pool, matrix, round_number=1, *, allow_dry=False):
    if type(round_number) is not int or not 1 <= round_number <= 2:
        raise ValueError('At most two explicit revision rounds; each needs a new source check')
    report = source_report(data, split, pool, matrix)
    if report['mode'] != 'live' and not allow_dry:
        raise ValueError('Offline placeholders cannot justify rule revision')
    statuses = {'needs_revision', 'insufficient_evidence'} | ({'offline_only'} if allow_dry else set())
    targets = {r['rule_id'] for r in report['rules'] if r['diagnostic_status'] in statuses}
    items = {r['pair_id']: r for r in data['items']}
    tasks = []
    for rule in pool['rules']:
        if rule['rule_id'] not in targets:
            continue
        for pair in rule['source_pair_ids']:
            item = items[pair]
            payload = {'pair_id': pair, 'input': item['input'], 'task_context': TASK_CONTEXT,
                       'label_unit': item['unit'], 'direction': 'contrast', 'round': round_number,
                       'outputs': {s: question_set(o['questions']) for s, o in zip('ab', item['options'])},
                       'author_preference': item['label']['preference'], 'author_comment': item['label']['comment'],
                       'diagnostic': next(r for r in report['rules'] if r['rule_id'] == rule['rule_id']),
                       'parent_rule': rule, 'source_checks': [row for row in matrix['rows']
                           if row['pair_id'] == pair and row['rule_id'] == rule['rule_id']]}
            tasks.append(job('revise_binary' if matrix.get('protocol') == 'binary' else 'revise_v2', payload, max_tokens=4096))
    return plan('discovery', data, split, tasks, protocol=matrix.get('protocol', 'v2'), labels_in_prompt=True,
                parent_pool_id=pool['pool_id'], source_report_id=report['source_report_id'],
                revision_round=round_number, source_evidence_mode=report['mode'],
                requires_cleaning_and_new_source_check=True)


def binary_comparison_plan(data, split, pool, case_rules, repetitions=3, seed=20261118,
                           *, protocol='v2', include_premise=False):
    """Matched criteria and context; randomized task order avoids fixed arm blocks."""
    import random
    check_pool(data, split, pool)
    if type(repetitions) is not int or repetitions < 2 or not case_rules:
        raise ValueError('Binary comparison needs cases and repeated judgments')
    if protocol not in {'v1', 'v2'} or type(include_premise) is not bool or (protocol == 'v1' and include_premise):
        raise ValueError('Premise diagnostics require repaired v2 comparison')
    arms = [('binary', 'judge_binary'), ('pairwise', 'judge' if protocol == 'v1' else 'judge_pairwise_v2')]
    if include_premise:
        arms.append(('premise', 'judge_binary_premise'))
    items = {r['case_id']: r for r in data['items']}
    rules = {r['rule_id']: r for r in pool['rules']}
    tasks = []
    for case, rule_id in case_rules.items():
        if case not in items or rule_id not in rules:
            raise ValueError('Unknown case or rule')
        item, rule = items[case], require_binary(rules[rule_id])
        for arm, kind in arms:
            for repeat in range(repetitions):
                for order in ('ab', 'ba'):
                    options = item['options'] if order == 'ab' else item['options'][::-1]
                    payload = {'input': item['input'], 'left': question_set(options[0]['questions']),
                               'right': question_set(options[1]['questions']), 'rules': [rule],
                               'task_context': TASK_CONTEXT, 'label_unit': item['unit']}
                    task = job(kind, payload)
                    if arm == 'pairwise' and protocol == 'v1':
                        task.pop('job_id')
                        task['system'] += ('使用task_context理解目标及约束。先判断给定规则是否适用，'
                            '再比较A/B哪侧违反得更严重；相同程度可打平，不适用或证据不足不要硬判。')
                        task = seal(task, 'job_id')
                    tasks.append({**task, 'task_id': digest([task['job_id'], item['pair_id'], arm, order, repeat]),
                                  'pair_id': item['pair_id'], 'rule_id': arm + ':' + rule_id,
                                  'order': order, 'repeat': repeat})
    random.Random(seed).shuffle(tasks)
    metadata = {} if protocol == 'v1' else {'diagnostic_arms': [arm for arm, _ in arms],
        'invalid_result_policy': 'retain',
        'premise_scope': 'relevant_factual_presuppositions_only' if include_premise else None}
    return plan('matrix', data, split, tasks, pool_id=pool['pool_id'], repetitions=repetitions,
                pool_derivation_mode=pool.get('derivation_mode', 'unverified'), labels_in_prompt=False,
                protocol='binary_vs_pairwise_' + protocol, scope='diagnostic', case_rules=case_rules,
                execution_order_seed=seed, independent_test=False, **metadata)


def diagnostic_plan(data, split, pool, case_rules, repetitions=3):
    """Three matched arms: legacy, context only, context plus structured evidence."""
    check_pool(data, split, pool)
    if type(repetitions) is not int or repetitions < 2 or not case_rules:
        raise ValueError('Diagnostics need cases and repeated judgments')
    items = {r['case_id']: r for r in data['items']}
    rules = {r['rule_id']: r for r in pool['rules']}
    tasks = []
    for case, rule_id in case_rules.items():
        if case not in items or rule_id not in rules:
            raise ValueError('Unknown case or rule')
        item, rule = items[case], rules[rule_id]
        for arm in ('legacy', 'context', 'structured'):
            for repeat in range(repetitions):
                for order in ('ab', 'ba'):
                    options = item['options'] if order == 'ab' else item['options'][::-1]
                    payload = {'input': item['input'], 'left': question_set(options[0]['questions']),
                               'right': question_set(options[1]['questions']),
                               'rules': [{k: rule[k] for k in ('text', 'when', 'check', 'abstain')}]}
                    if arm != 'legacy':
                        payload.update(task_context=deepcopy(TASK_CONTEXT), label_unit=item['unit'])
                    task = job('judge_v2' if arm == 'structured' else 'judge', payload)
                    if arm == 'context':
                        task.pop('job_id')
                        task['system'] += '使用task_context理解业务目标与约束，然后按给定规则判断。'
                        task = seal(task, 'job_id')
                    tasks.append({**task, 'task_id': digest([task['job_id'], item['pair_id'], arm, order, repeat]),
                                  'pair_id': item['pair_id'], 'rule_id': arm + ':' + rule_id,
                                  'order': order, 'repeat': repeat})
    return plan('matrix', data, split, tasks, pool_id=pool['pool_id'], repetitions=repetitions,
                pool_derivation_mode=pool.get('derivation_mode', 'unverified'), labels_in_prompt=False,
                protocol='three_arm_v1', scope='diagnostic', case_rules=case_rules,
                independent_test=False, purpose='context_and_protocol_diagnosis_not_release')


def diagnostic_report(frozen, matrix):
    if frozen.get('scope') != 'diagnostic':
        raise ValueError('Expected diagnostic plan')
    rows = checked_rows(frozen, matrix)
    report = []
    arms = frozen.get('diagnostic_arms') or (('binary', 'pairwise')
        if frozen.get('protocol') == 'binary_vs_pairwise_v1' else ('legacy', 'context', 'structured'))
    for arm in arms:
        matching = {key: row for key, row in rows.items() if key[1].startswith(arm + ':')}
        cases = {(k[0], k[1]) for k in matching}
        consistent = stable = 0
        for pair, rule in cases:
            for repeat in range(matrix['repetitions']):
                consistent += matching[pair, rule, 'ab', repeat]['decision'] == matching[pair, rule, 'ba', repeat]['decision']
            for order in ('ab', 'ba'):
                stable += len({matching[pair, rule, order, r]['decision'] for r in range(matrix['repetitions'])}) == 1
        report.append({'arm': arm, 'judgments': len(matching),
                       'outcomes': dict(Counter(r['decision'] for r in matching.values())),
                       'order_consistency': {'same': consistent, 'total': len(cases) * matrix['repetitions']},
                       'repeat_consistency': {'stable': stable, 'total': len(cases) * 2}})
    return {'mode': matrix['mode'], 'plan_id': frozen['plan_id'], 'matrix_id': matrix['matrix_id'],
            'arms': report, 'quality_claim': False,
            'note': 'Consistency alone is not correctness; inspect side applicability and evidence before judging improvement.'}
