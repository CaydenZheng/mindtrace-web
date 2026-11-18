"""Grouped development-only Auto Rubrics selection over a frozen verdict matrix.

Scores here select rules; they are NOT an independent estimate of generalization.
No provider calls are made by this module.
"""
import argparse
from collections import Counter
import math
import random

from pathlib import Path
from autorubric_data import read_dataset
from autorubric_binary import rule_fields
from review import digest, load
from run import file_hash, write_json
from summary_report import write_summary


def seal(value, key):
    return {**value, key: digest(value)}


def verify(value, key):
    payload = {k: v for k, v in value.items() if k != key}
    if value.get(key) != digest(payload):
        raise ValueError(f'{key} content/version mismatch')


def make_split(data, seed=20261116, discovery_fraction=.5):
    if not 0 < discovery_fraction < 1:
        raise ValueError('Discovery fraction must be between zero and one')
    groups = sorted({r['group_id'] for r in data['items']})
    if len(groups) < 4:
        raise ValueError('At least four development groups required for a diagnostic split')
    decisive_groups = {r['group_id'] for r in data['items'] if r['label']['preference'] in {'a', 'b'}}
    decisive = sorted(decisive_groups)
    other = sorted(set(groups) - decisive_groups)
    if len(decisive) < 3:
        raise ValueError('Need at least one discovery and two selection groups with explicit preferences')
    rng = random.Random(seed)
    rng.shuffle(decisive)
    rng.shuffle(other)
    decisive_count = max(1, min(len(decisive) - 2, round(len(decisive) * discovery_fraction)))
    other_count = round(len(other) * discovery_fraction)
    discovery = sorted(decisive[:decisive_count] + other[:other_count])
    selection = sorted(set(groups) - set(discovery))
    return seal({'schema_version': '1.0', 'dataset_id': data['dataset_id'], 'seed': seed,
                 'discovery_groups': discovery, 'selection_groups': selection,
                 'stratification': 'presence_of_explicit_preference_not_label_direction',
                 'purpose': 'development_selection_only', 'independent_test': False,
                 'grouping': data['grouping']}, 'split_id')


def check_split(data, split):
    verify(split, 'split_id')
    if split['dataset_id'] != data['dataset_id']:
        raise ValueError('Split refers to another dataset version')
    discovery, selection = set(split['discovery_groups']), set(split['selection_groups'])
    groups = {r['group_id'] for r in data['items']}
    if discovery & selection or discovery | selection != groups:
        raise ValueError('Split has leaking or missing groups')


def clean_rules(raw, data, split):
    """Validate provenance and merge exact duplicates; semantic cleaning is upstream."""
    check_split(data, split)
    sources = {r['pair_id']: r for r in data['items'] if r['group_id'] in split['discovery_groups']}
    rules, merges = {}, []
    for row in raw:
        text_fields = rule_fields(row)
        if any(not value for value in text_fields.values()):
            raise ValueError('Rules need text, scope, check and abstention conditions')
        identifiers = sorted(set(row['source_pair_ids']))
        if not identifiers or any(identifier not in sources for identifier in identifiers):
            raise ValueError('Rules may only derive from discovery groups')
        if any(sources[identifier]['label']['preference'] not in {'a', 'b'} for identifier in identifiers):
            raise ValueError('Rule discovery requires explicit preferences')
        identity = digest(text_fields)
        if identity in rules:
            merged = rules[identity]
            merged['source_pair_ids'] = sorted(set(merged['source_pair_ids']) | set(identifiers))
            merges.append({'raw_id': row.get('raw_id'), 'rule_id': identity, 'reason': 'exact_duplicate'})
        else:
            rules[identity] = {'rule_id': identity, 'version': 1, **text_fields,
                               'source_pair_ids': identifiers, 'status': 'candidate'}
        rules[identity]['source_label_revisions'] = {
            key: sources[key]['label']['revision'] for key in rules[identity]['source_pair_ids']}
    return seal({'schema_version': '1.0', 'dataset_id': data['dataset_id'], 'split_id': split['split_id'],
                 'rules': sorted(rules.values(), key=lambda row: row['rule_id']), 'merges': merges,
                 'semantic_cleaning_requires_review': True}, 'pool_id')


def check_pool(data, split, pool):
    verify(pool, 'pool_id')
    check_split(data, split)
    if pool['dataset_id'] != data['dataset_id'] or pool['split_id'] != split['split_id']:
        raise ValueError('Pool is not bound to this dataset and split')
    checked = clean_rules(pool['rules'], data, split)
    if checked['rules'] != pool['rules']:
        raise ValueError('Rule identity, provenance, status or revision mismatch')


def normalize_matrix(data, split, pool, matrix):
    check_pool(data, split, pool)
    verify(matrix, 'matrix_id')
    if matrix.get('scope', 'selection') != 'selection':
        raise ValueError('Selection requires a per-rule selection matrix')
    if (matrix['dataset_id'], matrix['split_id'], matrix['pool_id']) != (
            data['dataset_id'], split['split_id'], pool['pool_id']):
        raise ValueError('Matrix source/version mismatch')
    rules = {r['rule_id'] for r in pool['rules']}
    pairs = {r['pair_id'] for r in data['items'] if r['group_id'] in split['selection_groups']}
    repeats = matrix['repetitions']
    if type(repeats) is not int or repeats < 1:
        raise ValueError('Invalid repetition count')
    rows = {}
    for row in matrix['rows']:
        key = row['pair_id'], row['rule_id'], row['order'], row['repeat']
        if (key in rows or key[0] not in pairs or key[1] not in rules or key[2] not in ['ab', 'ba']
                or type(key[3]) is not int or key[3] not in range(repeats)):
            raise ValueError('Duplicate or unexpected matrix cell')
        if row['decision'] not in {'a', 'b', 'tie', 'not_applicable', 'abstain'}:
            raise ValueError('Invalid normalized verdict')
        rows[key] = row['decision']
    if len(rows) != len(rules) * len(pairs) * 2 * repeats:
        raise ValueError('Incomplete matrix; missing requests cannot silently become abstentions')
    combined, stats = {}, {}
    for rule in sorted(rules):
        consistent, repeat_stable, effective = 0, 0, 0
        outcomes = Counter()
        for pair in sorted(pairs):
            votes = []
            order_conflict = False
            for repeat in range(repeats):
                left, right = rows[pair, rule, 'ab', repeat], rows[pair, rule, 'ba', repeat]
                consistent += left == right
                order_conflict |= left != right
                votes.append(left if left == right else 'abstain')
            repeat_stable += len(set(votes)) == 1
            verdict = votes[0] if len(set(votes)) == 1 else 'abstain'
            effective += verdict in {'a', 'b'}
            combined[pair, rule] = verdict
            if order_conflict:
                outcomes['order_conflict'] += 1
            elif len(set(votes)) != 1:
                outcomes['repeat_conflict'] += 1
            else:
                outcomes[verdict if verdict not in {'a', 'b'} else 'decisive'] += 1
        stats[rule] = {'order_consistency': consistent / (len(pairs) * repeats) if pairs else None,
                       'repetition_consistency': repeat_stable / len(pairs) if repeats > 1 and pairs else None,
                       'decisive_coverage': effective / len(pairs) if pairs else None,
                       'pairs': len(pairs), 'repetitions': repeats, 'outcomes': dict(outcomes)}
    return combined, stats


def prediction(pair_id, rules, matrix):
    votes = Counter(matrix[pair_id, rule] for rule in rules)
    if votes['a'] == votes['b']:
        return 'abstain'
    return 'a' if votes['a'] > votes['b'] else 'b'


def metrics(items, rules, matrix, weights=None):
    if weights is None:
        weights = {r['group_id']: 1 for r in items}
    if any(type(w) not in {int, float} or not math.isfinite(w) or w < 0 for w in weights.values()):
        raise ValueError('Group weights must be finite and nonnegative')
    total = answered = correct = 0
    group_total, group_correct = Counter(), Counter()
    for row in items:
        if row['label']['preference'] not in {'a', 'b'}:
            continue
        weight = weights.get(row['group_id'], 0)
        verdict = prediction(row['pair_id'], rules, matrix)
        total += weight
        answered += weight * (verdict in {'a', 'b'})
        correct += weight * (verdict == row['label']['preference'])
        group_total[row['group_id']] += 1
        group_correct[row['group_id']] += verdict == row['label']['preference']
    group_weight = sum(weights.get(group, 0) for group in group_total)
    group_score = sum(weights.get(group, 0) * group_correct[group] / count
                      for group, count in group_total.items())
    return {'total': total, 'answered': answered, 'correct': correct,
            'accuracy_all': correct / total if total else None,
            'accuracy_answered': correct / answered if answered else None,
            'coverage': answered / total if total else None,
            'incorrect': answered - correct, 'abstentions': total - answered,
            'group_macro_accuracy': group_score / group_weight if group_weight else None}


def folds_for(groups, folds, seed):
    if folds < 2:
        raise ValueError('At least two folds required')
    groups = sorted(set(groups))
    random.Random(seed).shuffle(groups)
    count = min(folds, len(groups))
    return [sorted(groups[i::count]) for i in range(count)]


def greedy(items, rule_ids, matrix, *, seed=20261116, folds=5, max_rules=8, min_gain=0.0, weights=None):
    """Fit equal-vote rules to weighted group accuracy on the supplied training data."""
    if max_rules < 1 or min_gain < 0:
        raise ValueError('Invalid selection budget or gain')
    if weights is None:
        weights = Counter({r['group_id']: 1 for r in items})
    groups = {r['group_id'] for r in items if r['label']['preference'] in {'a', 'b'} and weights.get(r['group_id'], 0)}
    fold_groups = folds_for(groups, folds, seed)
    if not groups:
        return {'selected': [], 'fold_groups': fold_groups, 'steps': [], 'stop': 'insufficient_groups'}

    def assess(selected):
        scores = [metrics([r for r in items if r['group_id'] in group], selected, matrix, weights)
                  for group in fold_groups]
        # Averaging normalized one-group folds cancels bootstrap multiplicity.
        # The objective is computed before any diagnostic partitioning.
        return metrics(items, selected, matrix, weights)['group_macro_accuracy'], scores

    chosen, steps, score = [], [], 0.0
    stop = 'max_rules'
    while len(chosen) < max_rules:
        attempts = []
        for rule in sorted(set(rule_ids) - set(chosen)):
            value, fold_metrics = assess([*chosen, rule])
            attempts.append({'rule_id': rule, 'score': value, 'gain': value - score, 'fold_metrics': fold_metrics})
        if not attempts:
            stop = 'pool_exhausted'
            break
        best = max(attempts, key=lambda row: (row['score'], -sorted(rule_ids).index(row['rule_id'])))
        accepted = best['gain'] > min_gain + 1e-12
        steps.append({'candidates': attempts, 'selected': best['rule_id'] if accepted else None})
        if not accepted:
            stop = 'no_positive_gain'
            break
        chosen.append(best['rule_id'])
        score = best['score']
    return {'selected': chosen, 'fold_groups': fold_groups, 'steps': steps, 'stop': stop,
            'training_score': score, 'objective': 'weighted_group_accuracy',
            'metrics': metrics(items, chosen, matrix, weights)}


def fit_stable_rules(items, rule_ids, normalized, *, repetitions, sample_fraction,
                     frequency_threshold, top_k, seed, folds, max_rules, min_gain):
    """Run every label-dependent selection step using only these training items."""
    groups = sorted({r['group_id'] for r in items if r['label']['preference'] in {'a', 'b'}})
    rng, counts, runs = random.Random(seed), Counter(), []
    draws = max(1, math.ceil(len(groups) * sample_fraction))
    for iteration in range(repetitions):
        sampled = rng.choices(groups, k=draws)
        result = greedy(items, rule_ids, normalized, seed=seed + iteration, folds=folds,
                        max_rules=max_rules, min_gain=min_gain, weights=Counter(sampled))
        counts.update(result['selected'])
        runs.append({'iteration': iteration, 'sampled_groups': sampled, **result})
    frequency = {rule: counts[rule] / repetitions for rule in rule_ids}
    stable = sorted((rule for rule in rule_ids if counts[rule] > 0), key=lambda rule: (-frequency[rule], rule))
    if frequency_threshold is not None:
        stable = [rule for rule in stable if frequency[rule] >= frequency_threshold]
    stable = stable[:top_k]
    final = greedy(items, stable, normalized, seed=seed, folds=folds, max_rules=max_rules, min_gain=min_gain)
    return {'frequency': frequency, 'bootstrap_runs': runs, 'stable_pool': stable, 'final': final}


def cross_validate(items, rule_ids, normalized, **config):
    groups = sorted({r['group_id'] for r in items if r['label']['preference'] in {'a', 'b'}})
    partitions = folds_for(groups, config['folds'], config['seed'])
    reports, predictions, heldout_matrix = [], [], {}
    for index, validation_groups in enumerate(partitions):
        training = [r for r in items if r['group_id'] not in validation_groups]
        validation = [r for r in items if r['group_id'] in validation_groups]
        fitted = fit_stable_rules(training, rule_ids, normalized, **{**config, 'seed': config['seed'] + index})
        selected = fitted['final']['selected']
        reports.append({'fold': index, 'training_groups': sorted({r['group_id'] for r in training}),
                        'validation_groups': validation_groups, 'selected': selected,
                        'frequency': fitted['frequency'], 'stable_pool': fitted['stable_pool'],
                        'training_score': fitted['final'].get('training_score'),
                        'validation_metrics': metrics(validation, selected, normalized)})
        for item in validation:
            verdict = prediction(item['pair_id'], selected, normalized)
            heldout_matrix[item['pair_id'], 'heldout'] = verdict
            predictions.append({'pair_id': item['pair_id'], 'group_id': item['group_id'],
                                'fold': index, 'prediction': verdict})
    decisive = [r for r in items if r['label']['preference'] in {'a', 'b'}]
    return {'method': 'grouped_fold_local_bootstrap_and_selection', 'folds': reports,
            'predictions': predictions, 'metrics': metrics(decisive, ['heldout'], heldout_matrix),
            'scope': 'development_diagnostic_conditional_on_frozen_discovery_pool',
            'independent_test': False}


def select(data, split, pool, matrix, *, repetitions=200, sample_fraction=.7,
           frequency_threshold=None, top_k=8, seed=20261116, folds=5, max_rules=8, min_gain=0.0):
    if (type(repetitions) is not int or repetitions < 1 or not 0 < sample_fraction <= 1
            or type(top_k) is not int or top_k < 1
            or (frequency_threshold is not None and not 0 <= frequency_threshold <= 1)):
        raise ValueError('Invalid bootstrap configuration')
    normalized, rule_stats = normalize_matrix(data, split, pool, matrix)
    items = [r for r in data['items'] if r['group_id'] in split['selection_groups']]
    groups = sorted({r['group_id'] for r in items if r['label']['preference'] in {'a', 'b'}})
    if len(groups) < 2:
        raise ValueError('Need at least two selection groups with explicit preferences')
    rule_ids = [r['rule_id'] for r in pool['rules']]
    config = dict(repetitions=repetitions, sample_fraction=sample_fraction,
                  frequency_threshold=frequency_threshold, top_k=top_k, seed=seed,
                  folds=folds, max_rules=max_rules, min_gain=min_gain)
    heldout = cross_validate(items, rule_ids, normalized, **config)
    fitted = fit_stable_rules(items, rule_ids, normalized, **config)
    for rule in rule_ids:
        rule_stats[rule]['agreement'] = metrics(items, [rule], normalized)
    return seal({'schema_version': '2.0', 'status': 'candidate', 'mode': matrix['mode'],
                 'selector_sha256': file_hash(Path(__file__)),
                 'quality_evidence': matrix['mode'] == 'live', 'independent_quality_evidence': False,
                 'dataset_id': data['dataset_id'], 'split_id': split['split_id'], 'pool_id': pool['pool_id'],
                 'matrix_id': matrix['matrix_id'],
                 'config': {'bootstrap_repetitions': repetitions, 'sample_fraction': sample_fraction,
                            'draws_per_iteration': math.ceil(len(groups) * sample_fraction), 'with_replacement': True,
                            'frequency_threshold': frequency_threshold, 'seed': seed, 'folds': folds,
                            'top_k': top_k, 'objective': 'weighted_group_accuracy',
                            'max_rules': max_rules, 'min_gain': min_gain, 'aggregation': 'equal_vote_abstain_on_tie'},
                 'selection_groups_with_decisive_labels': len(groups),
                 'unlabeled_or_non_decisive': Counter(r['label']['preference'] or 'missing' for r in items
                                                     if r['label']['preference'] not in {'a', 'b'}),
                 'rule_stats': rule_stats, **fitted, 'cross_validation': heldout,
                 'release_blockers': ['full_ruleset_end_to_end_validation', 'independent_validation', 'author_release_review'],
                 'selection_scores_are_unbiased_estimate': False}, 'selection_id')


def save_selection(result, output):
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / 'selection.json', result)
    write_json(output / 'metrics.json', {k: result[k] for k in ['status', 'mode', 'frequency', 'final', 'cross_validation', 'release_blockers']})
    write_json(output / 'sources.json', {k: result[k] for k in ['dataset_id', 'split_id', 'pool_id', 'matrix_id', 'config']})
    write_summary(output, 'Auto Rubrics 开发筛选',
                  '结果仅为候选；离线占位结果不构成质量证据，开发筛选成绩也不代表独立测试成绩。',
                  [('规则稳定性', ['规则', '入选频率', '最终入选'],
                    [[r, f, r in result['final']['selected']] for r, f in result['frequency'].items()],
                    '训练组内有放回抽样，按加权组准确率贪心选择；频率排序形成候选池。'),
                   ('开发折外结果', ['正确', '总数', '覆盖率', '按组平均准确率'],
                    [[result['cross_validation']['metrics'][k] for k in
                      ['correct', 'total', 'coverage', 'group_macro_accuracy']]],
                    '每折仅用训练组完成Bootstrap与规则选择，再评留出组。历史材料已参与开发，结果仍属开发诊断。'),
                   ('发布前待完成', ['检查'], [[b] for b in result['release_blockers']],
                    '需要完整规则集实际评分与独立验证，不能直接发布。')])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--split', type=Path, required=True)
    parser.add_argument('--pool', type=Path, required=True)
    parser.add_argument('--matrix', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--top-k', type=int, default=8)
    parser.add_argument('--frequency-threshold', type=float)
    args = parser.parse_args()
    result = select(read_dataset(args.dataset), load(args.split), load(args.pool), load(args.matrix),
                    top_k=args.top_k, frequency_threshold=args.frequency_threshold)
    save_selection(result, args.output)
    print({'selected_rules': len(result['final']['selected']), 'status': result['status'], 'mode': result['mode']})
