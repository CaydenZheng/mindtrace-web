"""Binary state semantics, matched controls and bounded automatic refinement."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autorubric_binary import BINARY_FIELDS, binary_winner, derive
from autorubric_cycle import run_cycle
from autorubric_jobs import (collect_results, discovery_plan, dry_result, execute, matrix_plan,
                             validate_result, cleaning_plan, merge_plan)
from autorubric_select import clean_rules, seal, normalize_matrix
from autorubric_validation import binary_comparison_plan, diagnostic_report, source_report
from test_autorubric import fixtures


def binary_fixtures():
    data, split, raw, _, _ = fixtures()
    raw[0].update(pass_when='承接已表达的情绪再提问', fail_when='重复询问已知情绪对象',
                  insufficient_when='无法判断情绪对象是否已表达')
    return data, split, raw, clean_rules(raw, data, split)


def binary_evidence(task, left='pass', right='fail'):
    def side(name, verdict):
        return {'applicability': 'applies', 'verdict': verdict, 'source_quote': '疲惫',
                'output_quote': task['payload'][name], 'reason': '可核查的测试依据'}
    return {'assessments': [{'rule_index': i, 'left': side('left', left), 'right': side('right', right)}
                            for i in range(len(task['payload']['rules']))]}


class BinaryTests(unittest.TestCase):
    def test_binary_state_table_and_no_model_winner(self):
        data, split, _, pool = binary_fixtures()
        task = matrix_plan(data, split, pool, protocol='binary')['jobs'][0]
        for left, right, expected in [('pass', 'fail', 'left'), ('fail', 'pass', 'right'),
                                      ('pass', 'pass', 'tie'), ('fail', 'fail', 'tie'),
                                      ('insufficient_evidence', 'pass', 'abstain')]:
            value = binary_evidence(task, left, right)
            validate_result(task, json.dumps(value))
            self.assertEqual(derive(task, value)['winner'], expected)
        value = binary_evidence(task)
        value['winner'] = 'left'
        with self.assertRaises(ValueError):
            validate_result(task, json.dumps(value))
        for applicability, verdict, expected in [('not_applicable', None, 'not_applicable'),
                                                  ('uncertain', 'insufficient_evidence', 'abstain')]:
            value = binary_evidence(task)
            for side in ('left', 'right'):
                value['assessments'][0][side].update(applicability=applicability, verdict=verdict)
            self.assertEqual(derive(task, value)['winner'], expected)

    def test_missing_fabricated_or_contradictory_binary_evidence_rejected(self):
        data, split, _, pool = binary_fixtures()
        task = matrix_plan(data, split, pool, protocol='binary')['jobs'][0]
        for key, changed in [('verdict', 0), ('verdict', True), ('applicability', 'not_applicable'),
                             ('source_quote', '不存在的引文'), ('output_quote', ''), ('reason', '')]:
            value = binary_evidence(task)
            value['assessments'][0]['left'][key] = changed
            with self.subTest(key=key, value=changed), self.assertRaises(ValueError):
                validate_result(task, json.dumps(value))
        legacy = fixtures()[3]
        with self.assertRaises(ValueError):
            matrix_plan(data, split, legacy, protocol='binary')
        for protocol in ('legacy', 'v2'):
            with self.assertRaises(ValueError):
                matrix_plan(data, split, pool, protocol=protocol)

    def test_conditions_survive_cleaning_merge_and_change_rule_identity(self):
        data, split, raw, pool = binary_fixtures()
        altered = deepcopy(raw)
        altered[0]['fail_when'] += '，另一条件'
        self.assertNotEqual(pool['rules'][0]['rule_id'], clean_rules(altered, data, split)['rules'][0]['rule_id'])
        raw[0].pop('pass_when')
        with self.assertRaises(ValueError):
            clean_rules(raw, data, split)
        for frozen in (discovery_plan(data, split, protocol='binary'),
                       cleaning_plan(data, split, pool['rules']), merge_plan(data, split, pool['rules'])):
            for task in frozen['jobs']:
                result = dry_result(task)
                validate_result(task, json.dumps(result))
        merged = merge_plan(data, split, pool['rules'])
        self.assertIn('pass_when', merged['jobs'][0]['payload']['rules'][0])

    def test_binary_collection_keeps_raw_and_derived_separate_and_reports_unknown(self):
        data, split, _, pool = binary_fixtures()
        for scope in ('selection', 'source', 'full_ruleset'):
            frozen = matrix_plan(data, split, pool, protocol='binary', scope=scope)
            with tempfile.TemporaryDirectory() as tmp:
                execute(frozen, Path(tmp), max_provider_calls=len(frozen['jobs']))
                matrix = collect_results(frozen, Path(tmp))
                self.assertNotIn('winner', matrix['rows'][0]['evidence'])
                self.assertEqual(matrix['rows'][0]['derived']['origin'], 'deterministic_code')
                if scope == 'source':
                    report = source_report(data, split, pool, matrix)
                    self.assertIsNone(report['rules'][0]['violation_rates']['preferred']['rate'])
                    self.assertGreater(report['rules'][0]['violation_rates']['preferred']['insufficient'], 0)
                elif scope == 'selection':
                    normalized, _ = normalize_matrix(data, split, pool, matrix)
                    self.assertEqual(set(normalized.values()), {'abstain'})

    def test_comparison_arms_use_identical_inputs_rules_and_context(self):
        data, split, _, pool = binary_fixtures()
        cases = {data['items'][0]['case_id']: pool['rules'][0]['rule_id']}
        frozen = binary_comparison_plan(data, split, pool, cases)
        self.assertEqual(len(frozen['jobs']), 12)
        for order in ('ab', 'ba'):
            matched = [t for t in frozen['jobs'] if t['repeat'] == 0 and t['order'] == order]
            self.assertEqual(matched[0]['payload'], matched[1]['payload'])
            self.assertNotIn('author_comment', matched[0]['payload'])
        self.assertEqual(frozen, binary_comparison_plan(data, split, pool, cases))
        with tempfile.TemporaryDirectory() as tmp:
            execute(frozen, Path(tmp), max_provider_calls=12)
            report = diagnostic_report(frozen, collect_results(frozen, Path(tmp)))
            self.assertEqual({r['arm'] for r in report['arms']}, {'binary', 'pairwise'})

    def test_cycle_global_budget_resume_and_selection_group_isolation(self):
        data, split, _, _ = binary_fixtures()
        case = next(r['case_id'] for r in data['items'] if r['group_id'] in split['discovery_groups'])
        with tempfile.TemporaryDirectory() as tmp:
            first = run_cycle(data, split, Path(tmp), max_provider_calls=1, case_ids=[case])
            second = run_cycle(data, split, Path(tmp), max_provider_calls=1, case_ids=[case])
            self.assertEqual(first['status'], 'budget_exhausted')
            self.assertEqual(second['provider_attempts'], 1)
            self.assertEqual(second['new_live_provider_requests'], 0)
            with self.assertRaises(ValueError):
                run_cycle(data, split, Path(tmp), max_provider_calls=2, case_ids=[case])
        selection_case = next(r['case_id'] for r in data['items'] if r['group_id'] in split['selection_groups'])
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            run_cycle(data, split, Path(tmp), max_provider_calls=20, case_ids=[selection_case])
        with tempfile.TemporaryDirectory() as tmp:
            result = run_cycle(data, split, Path(tmp), max_provider_calls=5, case_ids=[case])
            resumed = run_cycle(data, split, Path(tmp), max_provider_calls=5, case_ids=[case])
            self.assertEqual(result['provider_attempts'], 5)
            self.assertEqual(resumed['provider_attempts'], 5)
            self.assertGreater(len(list((Path(tmp) / 'stages').glob('*/run.json'))), 1)

    def test_cycle_exercises_two_revisions_without_promoting_stubs(self):
        data, split, _, _ = binary_fixtures()
        case = next(r['case_id'] for r in data['items'] if r['group_id'] in split['discovery_groups'])

        def changing_stub(task):
            value = dry_result(task)
            if task['kind'] == 'revise_binary':
                value['rules'][0]['text'] += f"轮次{task['payload']['round']}"
            return value

        with tempfile.TemporaryDirectory() as tmp, patch('autorubric_jobs.dry_result', side_effect=changing_stub):
            result = run_cycle(data, split, Path(tmp), max_provider_calls=100, repetitions=2, case_ids=[case])
            self.assertEqual(result['status'], 'revision_limit_pending_review')
            self.assertEqual(len(result['history']), 3)
            self.assertEqual(result['rubric_status'], 'candidate')
            self.assertEqual(result['new_live_provider_requests'], 0)
            for index in (1, 2):
                recorded = json.loads((Path(tmp) / f'revision-results-r{index}.json').read_text(encoding='utf-8'))
                self.assertTrue(recorded['raw_lineage'][0]['parent_rule_id'])


if __name__ == '__main__':
    unittest.main()
