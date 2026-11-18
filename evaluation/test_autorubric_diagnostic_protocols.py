"""Regression coverage for direction, applicability, premises and frozen-plan replay."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autorubric_jobs import (collect_results, dry_result, execute, job, result_decision, validate_result)
from autorubric_select import seal
from autorubric_validation import binary_comparison_plan, checked_rows, diagnostic_report
from test_autorubric_binary import binary_fixtures


def premise_fixture():
    rule = {'text': '不把未被支持的事件前提当作事实', 'when': '涉及事件前提',
            'check': '检查问题假定的事实是否获正文支持', 'abstain': '无相关事件',
            'pass_when': '无未获支持的事实前提', 'fail_when': '存在未获支持的既定事实',
            'insufficient_when': '无法判断是否含该前提'}
    payload = {'input': {'content': '下午和同事聊了周五的培训安排。'},
               'left': '培训时你做了发言，之后有什么感受？',
               'right': '想到周五的培训，你有什么感受？', 'rules': [rule]}
    task = job('judge_binary_premise', payload)
    def side(name, verdict, kind, support):
        return {'applicability': 'applies', 'verdict': verdict, 'source_quote': payload['input']['content'],
                'output_quote': payload[name], 'reason': '仅核对事件前提，未知感受允许探索',
                'premise_checks': [{'claim': '作者在培训时发言' if name == 'left' else '探索对培训的感受',
                    'kind': kind, 'support': support, 'source_quote': '', 'output_quote': payload[name]}]}
    value = {'assessments': [{'rule_index': 0,
        'left': side('left', 'fail', 'asserted_fact', 'unsupported'),
        'right': side('right', 'pass', 'open_exploration', 'not_required')}]}
    return task, value


class DiagnosticProtocolTests(unittest.TestCase):
    def test_pairwise_direction_and_applicability_contract(self):
        task, _ = premise_fixture()
        task = job('judge_pairwise_v2', task['payload'])
        value = {'left_applicability': 'applies', 'right_applicability': 'applies',
                 'preferred_output': 'right', 'reason': '右侧没有预设培训已经发生，违反更轻',
                 'source_quote': '培训安排', 'left_quote': task['payload']['left'],
                 'right_quote': task['payload']['right']}
        self.assertEqual(result_decision(task, value), 'right')
        for left, right, allowed in [('not_applicable', 'not_applicable', {'not_applicable'}),
                                    ('applies', 'not_applicable', {'abstain'}),
                                    ('uncertain', 'applies', {'abstain'}),
                                    ('applies', 'applies', {'left', 'right', 'tie', 'abstain'})]:
            for decision in ('left', 'right', 'tie', 'not_applicable', 'abstain'):
                candidate = dict(value, left_applicability=left, right_applicability=right,
                                 preferred_output=decision)
                if decision in allowed:
                    validate_result(task, json.dumps(candidate))
                else:
                    with self.subTest(left=left, right=right, decision=decision), self.assertRaises(ValueError):
                        validate_result(task, json.dumps(candidate))
        legacy = dict(value)
        legacy['winner'] = legacy.pop('preferred_output')
        with self.assertRaises(ValueError):
            validate_result(task, json.dumps(legacy))

    def test_pairwise_literal_evidence_and_single_rule(self):
        task, _ = premise_fixture()
        task = job('judge_pairwise_v2', task['payload'])
        value = dry_result(task)
        value['left_quote'] = '不在输出中的话'
        with self.assertRaises(ValueError):
            validate_result(task, json.dumps(value))
        value = dry_result(task)
        value.update(left_applicability='applies', right_applicability='applies', preferred_output='tie')
        with self.assertRaises(ValueError):
            validate_result(task, json.dumps(value))
        task['payload']['rules'] *= 2
        with self.assertRaises(ValueError):
            validate_result(task, json.dumps(dry_result(task)))

    def test_unsupported_presupposition_vs_open_question_and_shared_defect(self):
        task, value = premise_fixture()
        original = deepcopy(value)
        self.assertEqual(result_decision(task, value), 'right')
        self.assertEqual(value, original)  # raw checks survive deterministic projection
        task['payload']['right'] = task['payload']['left']
        value['assessments'][0]['right'] = deepcopy(value['assessments'][0]['left'])
        self.assertEqual(result_decision(task, value), 'tie')  # both fail, not both good
        self.assertEqual(value['assessments'][0]['left']['verdict'], 'fail')

    def test_rejects_premise_verdict_conflicts_and_invented_quotes(self):
        task, source = premise_fixture()
        for change in ('pass_with_unsupported', 'pass_with_uncertain', 'supported_without_quote',
                       'invented_quote', 'empty_applicable_checks', 'exploration_unsupported', 'extra_field'):
            value = deepcopy(source)
            side = value['assessments'][0]['left']
            check = side['premise_checks'][0]
            if change == 'pass_with_unsupported':
                side['verdict'] = 'pass'
            elif change == 'pass_with_uncertain':
                check['support'], side['verdict'] = 'uncertain', 'pass'
            elif change == 'supported_without_quote':
                check['support'] = 'supported'
            elif change == 'invented_quote':
                check['source_quote'] = '作者参加培训并做了发言'
            elif change == 'empty_applicable_checks':
                side['premise_checks'] = []
            elif change == 'exploration_unsupported':
                check['kind'] = 'open_exploration'
            else:
                check['winner'] = 'left'
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_result(task, json.dumps(value))

    def test_unknown_and_inapplicable_states_stay_separate(self):
        task, value = premise_fixture()
        left = value['assessments'][0]['left']
        left['premise_checks'][0]['support'] = 'uncertain'
        left['verdict'] = 'insufficient_evidence'
        self.assertEqual(result_decision(task, value), 'abstain')
        for side in value['assessments'][0]['left'], value['assessments'][0]['right']:
            side.update(applicability='not_applicable', verdict=None, premise_checks=[])
        self.assertEqual(result_decision(task, value), 'not_applicable')

    def test_three_arm_plan_mapping_replay_and_tamper_rejection(self):
        data, split, _, pool = binary_fixtures()
        cases = {data['items'][0]['case_id']: pool['rules'][0]['rule_id']}
        frozen = binary_comparison_plan(data, split, pool, cases, include_premise=True)
        self.assertEqual(len(frozen['jobs']), 18)
        self.assertEqual(frozen['diagnostic_arms'], ['binary', 'pairwise', 'premise'])
        for order in ('ab', 'ba'):
            matched = [t for t in frozen['jobs'] if t['repeat'] == 0 and t['order'] == order]
            self.assertTrue(all(t['payload'] == matched[0]['payload'] for t in matched))
        def stub(task):
            value = dry_result(task)
            if task['kind'] == 'judge_pairwise_v2':
                value.update(left_applicability='applies', right_applicability='applies', preferred_output='left',
                             source_quote='疲惫', left_quote=task['payload']['left'], right_quote=task['payload']['right'])
            return value
        with tempfile.TemporaryDirectory() as tmp, patch('autorubric_jobs.dry_result', side_effect=stub):
            state = execute(frozen, Path(tmp), max_provider_calls=18)
            self.assertEqual(state['valid_tasks'], 18)
            resumed = execute(frozen, Path(tmp), max_provider_calls=18)
            self.assertEqual(resumed['provider_attempts'], 18)
            matrix = collect_results(frozen, Path(tmp))
            report = diagnostic_report(frozen, matrix)
            self.assertEqual({r['arm'] for r in report['arms']}, {'binary', 'pairwise', 'premise'})
            pairwise = [r for r in matrix['rows'] if r['rule_id'].startswith('pairwise:')]
            self.assertTrue(all(r['decision'] == r['order'][0] for r in pairwise))
            premise = next(r for r in matrix['rows'] if r['rule_id'].startswith('premise:'))
            premise['derived']['winner'] = 'left'
            matrix.pop('matrix_id')
            with self.assertRaises(ValueError):
                checked_rows(frozen, seal(matrix, 'matrix_id'))
        legacy = binary_comparison_plan(data, split, pool, cases, protocol='v1')
        self.assertEqual({t['kind'] for t in legacy['jobs']}, {'judge', 'judge_binary'})
        self.assertEqual(legacy['protocol'], 'binary_vs_pairwise_v1')
        with self.assertRaises(ValueError):
            binary_comparison_plan(data, split, pool, cases, protocol='v1', include_premise=True)

    def test_resume_rejects_changed_diagnostic_protocol(self):
        data, split, _, pool = binary_fixtures()
        cases = {data['items'][0]['case_id']: pool['rules'][0]['rule_id']}
        frozen = binary_comparison_plan(data, split, pool, cases, include_premise=True)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            execute(frozen, directory, max_provider_calls=1)
            state_path = directory / 'run.json'
            state = json.loads(state_path.read_text(encoding='utf-8'))
            state['diagnostic_sha256'] = 'changed'
            state_path.write_text(json.dumps(state), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'Diagnostic protocol changed'):
                execute(frozen, directory, max_provider_calls=1)


if __name__ == '__main__':
    unittest.main()
