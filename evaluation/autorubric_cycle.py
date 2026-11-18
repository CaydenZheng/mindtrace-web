"""Bounded binary discover/check/revise loop; budgets cover all stages and retries."""
import argparse
from pathlib import Path

from autorubric_data import read_dataset
from autorubric_jobs import cleaning_plan, collect_results, discovery_plan, execute, matrix_plan, merge_plan
from autorubric_select import check_split, clean_rules, seal, verify
from autorubric_validation import revision_plan, source_report
from review import load
from run import file_hash, write_json


class BudgetStop(RuntimeError):
    pass


def freeze(path, value):
    if path.exists():
        if load(path) != value:
            raise ValueError(f'Frozen workflow artifact changed: {path.name}')
    else:
        write_json(path, value)


def run_cycle(data, split, output, *, max_provider_calls, mode='dry', max_revisions=2,
              repetitions=3, case_ids=None):
    verify(data, 'dataset_id')
    if data.get('role') != 'development' or 'rubric_learning' not in data.get('allowed_uses', []):
        raise ValueError('Cycle only accepts development rubric-learning data')
    check_split(data, split)
    if (mode not in {'dry', 'live'} or type(max_provider_calls) is not int or max_provider_calls < 1
            or type(max_revisions) is not int or not 0 <= max_revisions <= 2
            or type(repetitions) is not int or repetitions < 1):
        raise ValueError('Invalid cycle budget or revision limit')
    eligible = {r['case_id'] for r in data['items'] if r['group_id'] in split['discovery_groups']
                and r['label']['preference'] in {'a', 'b'}}
    requested = set(case_ids) if case_ids is not None else eligible
    if not requested or not requested <= eligible:
        raise ValueError('Cycle learning only accepts decisive discovery cases')
    output.mkdir(parents=True, exist_ok=True)
    lock = output / 'cycle.lock'
    with lock.open('x', encoding='utf-8') as handle:
        handle.write('single workflow owner')
    try:
        return _run(data, split, output, requested, max_provider_calls, mode, max_revisions, repetitions)
    finally:
        lock.unlink()


def _run(data, split, output, requested, cap, mode, max_revisions, repetitions):
    config = {'dataset_id': data['dataset_id'], 'split_id': split['split_id'],
              'case_ids': sorted(requested), 'mode': mode, 'max_provider_calls': cap,
              'max_revisions': max_revisions, 'repetitions': repetitions,
              'code': {p.name: file_hash(p) for p in Path(__file__).parent.glob('autorubric*.py')}}
    freeze(output / 'config.json', config)
    freeze(output / 'split.json', split)
    stages = output / 'stages'
    stages.mkdir(exist_ok=True)

    def total():
        return sum(load(p)['provider_attempts'] for p in stages.glob('*/run.json'))

    def stage(frozen, name):
        directory = stages / name
        state_path = directory / 'run.json'
        state = load(state_path) if state_path.exists() else None
        stage_cap = state['max_provider_calls'] if state else cap - total()
        if stage_cap < 1:
            raise BudgetStop('Global dispatch budget exhausted')
        while True:
            before = total()
            if before > cap:
                raise ValueError('Workflow budget ledger exceeds authorized cap')
            if before == cap and (not state or state['status'] != 'completed'):
                raise BudgetStop('Global dispatch budget exhausted')
            # The cap was reserved from the remaining global allowance when this
            # sequential stage started. Resume never resets it.
            state = execute(frozen, directory, mode=mode, max_provider_calls=stage_cap)
            if total() > cap:
                raise ValueError('Workflow budget invariant violated')
            if state['status'] == 'completed':
                return collect_results(frozen, directory)
            if total() == before or total() >= cap:
                raise BudgetStop('Incomplete stage at dispatch limit')

    history, last_pool = [], None
    status = 'no_candidates'
    try:
        discovery = discovery_plan(data, split, rounds=1, protocol='binary')
        by_pair = {r['pair_id']: r['case_id'] for r in data['items']}
        discovery = {k: v for k, v in discovery.items() if k != 'plan_id'}
        discovery['jobs'] = [t for t in discovery['jobs'] if by_pair[t['payload']['pair_id']] in requested]
        discovery['task_count'] = len(discovery['jobs'])
        discovery['suggested_attempt_cap'] = 3 * discovery['task_count']
        discovery = seal(discovery, 'plan_id')
        discovered = stage(discovery, '00-discovery')
        freeze(output / 'discovery-results.json', discovered)
        raw = discovered['rules']
        for round_number in range(max_revisions + 1):
            if not raw:
                status = 'no_candidates'
                break
            cleaned = stage(cleaning_plan(data, split, raw), f'r{round_number}-clean')
            merged = stage(merge_plan(data, split, cleaned['rules']), f'r{round_number}-merge')
            pool = clean_rules(merged['rules'], data, split)
            pool.pop('pool_id')
            pool.update(derivation_mode=mode, cleaning_audit=cleaned['cleaning_changes'],
                        merging_audit=merged['cleaning_changes'])
            pool = seal(pool, 'pool_id')
            freeze(output / f'pool-r{round_number}.json', pool)
            if last_pool and pool['rules'] == last_pool['rules']:
                status = 'no_rule_change'
                break
            last_pool = pool
            if not pool['rules']:
                status = 'no_candidates'
                break
            source = stage(matrix_plan(data, split, pool, repetitions=repetitions,
                                       protocol='binary', scope='source'), f'r{round_number}-source')
            freeze(output / f'source-matrix-r{round_number}.json', source)
            report = source_report(data, split, pool, source)
            freeze(output / f'source-report-r{round_number}.json', report)
            history.append({'round': round_number, 'pool_id': pool['pool_id'],
                            'source_report_id': report['source_report_id'],
                            'statuses': {r['rule_id']: r['diagnostic_status'] for r in report['rules']}})
            targets = {r['rule_id'] for r in report['rules'] if r['diagnostic_status'] in
                       {'needs_revision', 'insufficient_evidence', 'offline_only'}}
            if not targets:
                status = 'source_checks_complete_pending_review'
                break
            if round_number == max_revisions:
                status = 'revision_limit_pending_review'
                break
            revision = revision_plan(data, split, pool, source, round_number + 1, allow_dry=mode == 'dry')
            revised = stage(revision, f'r{round_number + 1}-revise')
            freeze(output / f'revision-results-r{round_number + 1}.json', revised)
            retained = [{**r, 'raw_id': 'retained:' + r['rule_id']} for r in pool['rules'] if r['rule_id'] not in targets]
            raw = retained + revised['rules']
    except BudgetStop as error:
        status = 'budget_exhausted'
        freeze(output / 'budget-stop.json', {'reason': 'global_dispatch_limit', 'cap': cap})
    result = {'status': status, 'mode': mode, 'provider_attempts': total(), 'max_provider_calls': cap,
              'new_live_provider_requests': total() if mode == 'live' else 0,
              'revision_limit': max_revisions, 'history': history,
              'last_evaluated_pool_id': history[-1]['pool_id'] if history else None,
              'rubric_status': 'candidate', 'independent_quality_evidence': False,
              'release_blockers': ['semantic_review', 'cross_event_selection', 'full_ruleset_validation', 'independent_validation']}
    write_json(output / 'cycle-summary.json', result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('dataset', 'split', 'output'):
        parser.add_argument('--' + key, type=Path, required=True)
    parser.add_argument('--case-ids', nargs='+')
    parser.add_argument('--mode', choices=('dry', 'live'), default='dry')
    parser.add_argument('--max-provider-calls', type=int, required=True)
    parser.add_argument('--max-revisions', type=int, default=2)
    parser.add_argument('--repetitions', type=int, default=3)
    args = parser.parse_args()
    print(run_cycle(read_dataset(args.dataset), load(args.split), args.output,
                    max_provider_calls=args.max_provider_calls, mode=args.mode, max_revisions=args.max_revisions,
                    repetitions=args.repetitions, case_ids=args.case_ids))
