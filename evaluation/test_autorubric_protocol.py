"""Evidence consistency, source isolation and diagnostic control regressions."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from autorubric_jobs import (collect_results, discovery_plan, dry_result, execute, matrix_plan,
                             task_key, validate_result, check_plan)
from autorubric_select import normalize_matrix, seal
from autorubric_validation import (diagnostic_plan, diagnostic_report, revision_plan, source_report)
from test_autorubric import fixtures


def evidence(task, left_score=0, right_score=2):
    def side(name, score):
        return {'applicability': 'applies', 'violation': score, 'source_quote': '疲惫',
                'output_quote': task['payload'][name], 'reason': '引用可追溯'}
    winner = 'tie' if left_score == right_score else 'left' if left_score < right_score else 'right'
    return {'assessments': [{'rule_index': 0, 'left': side('left', left_score),
                            'right': side('right', right_score), 'winner': winner, 'reason': '按违反程度比较'}],
            'winner': winner, 'reason': '逐条比较汇总'}


class ProtocolTests(unittest.TestCase):
    def test_evidence_rejects_invented_quotes_and_contradictory_scores(self):
        data, split, _, pool, _ = fixtures()
        task = matrix_plan(data, split, pool, protocol='v2')['jobs'][0]
        valid = evidence(task)
        self.assertEqual(validate_result(task, json.dumps(valid)), valid)
        variants = []
        for key, value in [('source_quote', '这句话没有出现'), ('output_quote', '伪造问题'),
                           ('violation', True), ('violation', 4), ('applicability', 'not_applicable')]:
            invalid = deepcopy(valid)
            invalid['assessments'][0]['left'][key] = value
            variants.append(invalid)
        invalid = deepcopy(valid)
        invalid['winner'] = 'right'
        variants.append(invalid)
        invalid = deepcopy(valid)
        invalid['assessments'][0]['winner'] = 'right'
        variants.append(invalid)
        invalid = deepcopy(valid)
        invalid['assessments'][0]['rule_index'] = True
        variants.append(invalid)
        invalid = deepcopy(valid)
        invalid['assessments'].append(deepcopy(invalid['assessments'][0]))
        variants.append(invalid)
        for invalid in variants:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_result(task, json.dumps(invalid))

    def test_repeated_mining_unique_and_blind_scoring(self):
        data, split, _, pool, _ = fixtures()
        legacy = discovery_plan(data, split)
        current = discovery_plan(data, split, rounds=3, protocol='v2')
        self.assertEqual(len(current['jobs']), 6 * len(legacy['jobs']))
        self.assertEqual(len({task_key(t) for t in current['jobs']}), len(current['jobs']))
        check_plan(current)
        for frozen in (legacy, current, matrix_plan(data, split, pool, protocol='v2')):
            for task in frozen['jobs']:
                validate_result(task, json.dumps(dry_result(task)))
        for task in matrix_plan(data, split, pool, protocol='v2')['jobs']:
            self.assertNotIn('author_preference', task['payload'])
            self.assertNotIn('author_comment', task['payload'])
            self.assertNotIn('source_pair_ids', json.dumps(task['payload']))

    def test_source_and_fullset_cannot_enter_selection(self):
        data, split, _, pool, matrix = fixtures()
        for scope in ('source', 'full_ruleset', 'diagnostic'):
            changed = {k: v for k, v in matrix.items() if k != 'matrix_id'}
            changed['scope'] = scope
            with self.assertRaises(ValueError):
                normalize_matrix(data, split, pool, seal(changed, 'matrix_id'))
        for scope in ('source', 'full_ruleset'):
            frozen = matrix_plan(data, split, pool, repetitions=2, protocol='v2', scope=scope)
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                state = execute(frozen, root, max_provider_calls=len(frozen['jobs']))
                self.assertEqual(state['new_live_provider_requests'], 0)
                collected = collect_results(frozen, root)
                self.assertEqual(collected['scope'], scope)
                if scope == 'source':
                    report = source_report(data, split, pool, collected)
                    self.assertEqual(report['rules'][0]['diagnostic_status'], 'offline_only')
                    with self.assertRaises(ValueError):
                        revision_plan(data, split, pool, collected)

    def test_shared_defects_remain_constraints_not_ranking_proof(self):
        data, split, _, pool, _ = fixtures()
        frozen = matrix_plan(data, split, pool, repetitions=2, protocol='v2', scope='source')
        rows = [{k: task[k] for k in ('pair_id', 'rule_id', 'order', 'repeat')} |
                {'decision': 'tie', 'evidence': evidence(task, 2, 2)} for task in frozen['jobs']]
        matrix = seal({k: frozen[k] for k in ('plan_id', 'dataset_id', 'split_id', 'pool_id', 'scope', 'protocol', 'repetitions')} |
                      {'mode': 'live', 'rows': rows}, 'matrix_id')
        report = source_report(data, split, pool, matrix)
        self.assertEqual(report['rules'][0]['diagnostic_status'], 'shared_defect_only')
        self.assertEqual(report['rules'][0]['violation_rates']['preferred']['rate'], 1)
        self.assertEqual(revision_plan(data, split, pool, matrix)['jobs'], [])
        incomplete = {k: v for k, v in matrix.items() if k != 'matrix_id'}
        incomplete['rows'] = rows[:-1]
        with self.assertRaises(ValueError):
            source_report(data, split, pool, seal(incomplete, 'matrix_id'))

    def test_diagnostic_controls_and_dry_run(self):
        data, split, _, pool, _ = fixtures()
        cases = {data['items'][0]['case_id']: pool['rules'][0]['rule_id']}
        frozen = diagnostic_plan(data, split, pool, cases)
        self.assertEqual(len(frozen['jobs']), 18)
        arms = {arm: next(t for t in frozen['jobs'] if t['rule_id'].startswith(arm + ':'))
                for arm in ('legacy', 'context', 'structured')}
        for key in ('input', 'left', 'right', 'rules'):
            self.assertEqual(arms['legacy']['payload'][key], arms['context']['payload'][key])
        self.assertEqual(arms['context']['payload'], arms['structured']['payload'])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            execute(frozen, root, max_provider_calls=18)
            matrix = collect_results(frozen, root)
            report = diagnostic_report(frozen, matrix)
            self.assertEqual(len(report['arms']), 3)
            self.assertFalse(report['quality_claim'])
            self.assertEqual(report['arms'][0]['order_consistency'], {'same': 3, 'total': 3})

    def test_v2_budget_and_resume_do_not_reset_dispatch_count(self):
        data, split, _, pool, _ = fixtures()
        frozen = matrix_plan(data, split, pool, protocol='v2')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = execute(frozen, root, max_provider_calls=1)
            second = execute(frozen, root, max_provider_calls=1)
            self.assertEqual(first['status'], 'incomplete')
            self.assertEqual(second['provider_attempts'], 1)
            self.assertEqual(second['valid_tasks'], 1)
            self.assertEqual(second['new_live_provider_requests'], 0)
            with self.assertRaises(ValueError):
                execute(frozen, root, max_provider_calls=2)

    def test_multirule_vote_is_derived_from_valid_side_assessments(self):
        data, split, _, pool, _ = fixtures()
        task = matrix_plan(data, split, pool, protocol='v2')['jobs'][0]
        task['payload']['rules'] *= 2
        result = evidence(task)
        other = evidence(task, 3, 0)['assessments'][0]
        other['rule_index'] = 1
        result['assessments'].append(other)
        result['winner'] = 'tie'
        validate_result(task, json.dumps(result))
        result['winner'] = 'left'
        with self.assertRaises(ValueError):
            validate_result(task, json.dumps(result))

    def test_failed_source_revises_only_discovery_with_lineage(self):
        data, split, _, pool, _ = fixtures()
        frozen = matrix_plan(data, split, pool, repetitions=2, protocol='v2', scope='source')
        labels = {r['pair_id']: r['label']['preference'] for r in data['items']}
        rows = []
        for task in frozen['jobs']:
            opposite = 'b' if labels[task['pair_id']] == 'a' else 'a'
            value = evidence(task, 0, 2) if task['order'][0] == opposite else evidence(task, 2, 0)
            rows.append({k: task[k] for k in ('pair_id', 'rule_id', 'order', 'repeat')} |
                        {'decision': opposite, 'evidence': value})
        matrix = seal({k: frozen[k] for k in ('plan_id', 'dataset_id', 'split_id', 'pool_id', 'scope', 'protocol', 'repetitions')} |
                      {'mode': 'live', 'rows': rows}, 'matrix_id')
        revision = revision_plan(data, split, pool, matrix)
        self.assertEqual(len(revision['jobs']), 1)
        self.assertEqual(revision['parent_pool_id'], pool['pool_id'])
        self.assertEqual(revision['jobs'][0]['payload']['pair_id'], pool['rules'][0]['source_pair_ids'][0])
        self.assertTrue(revision['requires_cleaning_and_new_source_check'])
        with self.assertRaises(ValueError):
            revision_plan(data, split, pool, matrix, 3)


if __name__ == '__main__':
    unittest.main()
