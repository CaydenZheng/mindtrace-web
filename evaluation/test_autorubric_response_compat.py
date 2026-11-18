"""Harmless notes never erase evidence; terminal invalids never silently resample."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autorubric_jobs import (collect_results, dry_result, execute, job, result_decision,
                             task_key, validate_result)
from autorubric_response_compat import derive_with_notes
from autorubric_select import seal
from autorubric_validation import binary_comparison_plan
from test_autorubric_binary import binary_fixtures
from test_autorubric_diagnostic_protocols import premise_fixture


class ResponseCompatibilityTests(unittest.TestCase):
    def test_optional_notes_preserved_without_changing_decision_or_legacy(self):
        task, raw = premise_fixture()
        raw['assessments'][0]['left']['premise_checks'][0]['reason'] = '解释，不是新判决'
        original = deepcopy(raw)
        with self.assertRaises(ValueError):
            validate_result(task, json.dumps(raw))
        new = job('judge_binary_premise_notes_v2', task['payload'])
        self.assertEqual(new['system'], task['system'])
        self.assertNotEqual(new['job_id'], task['job_id'])
        self.assertEqual(validate_result(new, json.dumps(raw)), original)
        self.assertEqual(result_decision(new, raw), 'right')
        self.assertEqual(raw, original)
        self.assertEqual(len(derive_with_notes(new, raw)['compatibility_notes']), 1)

    def test_notes_do_not_hide_missing_evidence_or_conflicting_verdicts(self):
        old, fixture = premise_fixture()
        task = job('judge_binary_premise_notes_v2', old['payload'])
        for mutation in ('extra_decision', 'missing_quote', 'invented_quote', 'conflicting_verdict', 'nontext_note'):
            raw = deepcopy(fixture)
            side = raw['assessments'][0]['left']
            check = side['premise_checks'][0]
            check['reason'] = '说明'
            if mutation == 'extra_decision':
                check['winner'] = 'left'
            elif mutation == 'missing_quote':
                side.pop('source_quote')
            elif mutation == 'invented_quote':
                side['source_quote'] = '培训已经举办了'
            elif mutation == 'conflicting_verdict':
                side['verdict'] = 'pass'
            else:
                check['reason'] = {'verdict': 'pass'}
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                validate_result(task, json.dumps(raw))

    def test_retain_invalid_first_response_on_resume_and_keep_later_tasks(self):
        data, split, _, pool = binary_fixtures()
        cases = {data['items'][0]['case_id']: pool['rules'][0]['rule_id']}
        frozen = binary_comparison_plan(data, split, pool, cases)
        self.assertEqual(frozen['invalid_result_policy'], 'retain')
        frozen.pop('plan_id')
        frozen['invalid_result_policy'] = 'retain'
        frozen = seal(frozen, 'plan_id')
        first_key = task_key(frozen['jobs'][0])
        def response(task):
            if task_key(task) == first_key:
                return {'bad': 'preserve me'}
            return dry_result(task)
        with tempfile.TemporaryDirectory() as tmp, patch('autorubric_jobs.dry_result', side_effect=response):
            path = Path(tmp)
            state = execute(frozen, path, max_provider_calls=20)
            self.assertEqual(state['status'], 'completed_with_invalid')
            self.assertEqual(state['invalid_tasks'], 1)
            self.assertEqual(state['valid_tasks'], 11)
            self.assertEqual(state['provider_attempts'], 12)
            saved = (path / 'results' / (first_key + '.json')).read_bytes()
            self.assertEqual(json.loads(saved)['raw_response'], '{"bad": "preserve me"}')
            resumed = execute(frozen, path, max_provider_calls=20)
            self.assertEqual(resumed['provider_attempts'], 12)
            self.assertEqual((path / 'results' / (first_key + '.json')).read_bytes(), saved)
            with self.assertRaises(ValueError):
                collect_results(frozen, path)  # invalid is never turned into a tie or abstention


if __name__ == '__main__':
    unittest.main()
