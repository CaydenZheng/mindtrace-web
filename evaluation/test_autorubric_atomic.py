"""Synthetic probes keep demonstrations, target labels and invalid results separate."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from autorubric_atomic import atomic_plan, atomic_report, boundary_plan, FACT_RULE, FACT_RULE_V11
from autorubric_jobs import collect_results, execute, validate_result
from autorubric_select import seal


def material():
    def item(identifier, group, role, target):
        return {'id': identifier, 'group': group, 'role': role, 'input': '今天谈到明天的活动。',
                'output': '你已经参加活动了吗？', 'expected_verdict': target, 'reason': 'synthetic target', 'synthetic': True}
    return {'purpose': 'atomic_fact_grounding_diagnosis', 'pending_author': [],
            'samples': [item('d1', 'demo', 'demonstration', 'pass'), item('e1', 'eval', 'diagnostic', 'pass'),
                        item('e2', 'eval2', 'diagnostic', 'fail')], 'author_reviewed_boundary': []}


class AtomicTests(unittest.TestCase):
    def test_boundary_plan_changes_only_rule_and_keeps_targets_and_provenance_local(self):
        source = {'purpose': 'fact_boundary_regression', 'role': 'development', 'allowed_uses': ['rubric_learning'],
                  'pending_author': [], 'samples': [
                      {'id': 's', 'group': 'synthetic', 'role': 'diagnostic', 'synthetic': True,
                       'input': '昨天再次登台。', 'output': '和上次相比？', 'expected_verdict': 'pass'},
                      {'id': 'r', 'group': 'real', 'role': 'diagnostic', 'synthetic': False,
                       'input': '讨论登台安排。', 'output': '登台后呢？', 'expected_verdict': 'fail',
                       'source_pair_id': 'pair', 'source_question_id': 'question'}]}
        frozen = boundary_plan(source)
        self.assertEqual(len(frozen['jobs']), 8)
        self.assertEqual(len({t['task_id'] for t in frozen['jobs']}), 8)
        self.assertEqual(FACT_RULE['version'], 'fact-boundary-author-calibrated-1.0')
        self.assertNotEqual(FACT_RULE['version'], FACT_RULE_V11['version'])
        for case in ('s', 'r'):
            tasks = [t for t in frozen['jobs'] if t['case_id'] == case and t['repeat'] == 0]
            payloads = [deepcopy(t['payload']) for t in tasks]
            for payload in payloads:
                payload.pop('criterion')
                self.assertEqual(set(payload), {'input', 'question', 'examples'})
                self.assertEqual(payload['examples'], [])
            self.assertEqual(payloads[0], payloads[1])
        with tempfile.TemporaryDirectory() as tmp:
            execute(frozen, Path(tmp), max_provider_calls=8)
            rows = [json.loads(p.read_text(encoding='utf-8')) for p in (Path(tmp)/'results').glob('*.json')]
            report = atomic_report(frozen, rows, source)
            self.assertEqual(len(report['domain_metrics']), 4)
            self.assertTrue(all(r['distinct_cases'] == 1 and r['denominator_all_tasks'] == 2 for r in report['domain_metrics']))
        source['samples'][1].pop('source_question_id')
        with self.assertRaises(ValueError):
            boundary_plan(source)

    def test_conditions_match_except_demonstrations_and_never_send_target_label(self):
        source = material()
        frozen = atomic_plan(source)
        self.assertEqual(len(frozen['jobs']), 4)
        self.assertEqual(frozen['invalid_result_policy'], 'retain')
        for identifier in ('e1', 'e2'):
            jobs = [t for t in frozen['jobs'] if t['case_id'] == identifier]
            a, b = [deepcopy(t['payload']) for t in jobs]
            a.pop('examples')
            b.pop('examples')
            self.assertEqual(a, b)
            self.assertEqual(set(a), {'input', 'question', 'criterion'})
        source['samples'][1]['group'] = 'demo'
        with self.assertRaises(ValueError):
            atomic_plan(source)
        source = material()
        source['pending_author'] = ['unresolved']
        with self.assertRaises(ValueError):
            atomic_plan(source)

    def test_minimal_response_rejects_nonliteral_evidence_but_retains_note(self):
        task = atomic_plan(material())['jobs'][0]
        value = {'verdict': 'pass', 'source_quote': '', 'output_quote': '已经参加活动', 'reason': '确认是否发生', 'note': 'optional'}
        self.assertEqual(validate_result(task, json.dumps(value)), value)
        for key, changed in [('source_quote', '原文没有'), ('output_quote', ''), ('verdict', 'left'), ('note', {})]:
            candidate = dict(value, **{key: changed})
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_result(task, json.dumps(candidate))

    def test_metrics_include_missing_invalid_and_insufficient_in_denominator(self):
        source = material()
        frozen = atomic_plan(source)
        rows = []
        for task in frozen['jobs']:
            if task['condition'] == 'with_examples' and task['case_id'] == 'e2':
                continue
            invalid = task['case_id'] == 'e2'
            value = {'verdict': 'insufficient_evidence', 'source_quote': '', 'output_quote': task['payload']['question'], 'reason': 'uncertain'}
            rows.append(seal({'task_key': task['task_id'], 'plan_id': frozen['plan_id'], 'mode': 'dry',
                              'status': 'invalid_result' if invalid else 'valid', 'value': None if invalid else value}, 'result_id'))
        report = atomic_report(frozen, rows, source)
        self.assertTrue(all(r['denominator_all_tasks'] == 2 for r in report['metrics']))
        self.assertEqual(sum(r['invalid'] for r in report['metrics']), 1)
        self.assertEqual(sum(r['missing'] for r in report['metrics']), 1)
        self.assertEqual(sum(r['insufficient_evidence'] for r in report['metrics']), 2)
        with self.assertRaises(ValueError):
            atomic_report(frozen, rows + rows[:1], source)

    def test_dry_runner_uses_app_client_and_exports_atomic_evidence(self):
        source = material()
        frozen = atomic_plan(source)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            state = execute(frozen, path, max_provider_calls=4)
            self.assertEqual(state['status'], 'completed')
            self.assertEqual(state['new_live_provider_requests'], 0)
            self.assertEqual(len(collect_results(frozen, path)['items']), 4)
            rows = [json.loads(p.read_text(encoding='utf-8')) for p in (path / 'results').glob('*.json')]
            self.assertEqual(atomic_report(frozen, rows, source)['mode'], 'dry')


if __name__ == '__main__':
    unittest.main()
