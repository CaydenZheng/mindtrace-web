"""Leakage, provenance, bootstrap, annotation and dispatch-budget regression tests."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autorubric_data import apply_groups, import_review, read_dataset, save_dataset
from autorubric_export import normalize
from autorubric_screen import screen
from autorubric_baselines import prepare as baseline_plan
from autorubric_jobs import (cleaning_plan, collect_results, discovery_plan, execute, matrix_plan,
                             dry_result, merge_plan, validate_result)
from autorubric_select import (check_split, clean_rules, make_split, metrics, normalize_matrix,
                               prediction, seal, select)
from review import digest, load
from run import write_json


def dataset():
    items = []
    for i in range(16):
        items.append({'pair_id': f'p{i}', 'case_id': f'c{i}', 'group_id': f'g{i // 2}', 'unit': 'output_set_pair',
                      'input': {'content': '今天加班，感到疲惫。'},
                      'options': [{'output_id': f'q{i}{s}', 'questions': [{'text': f'问题{s}？'}]} for s in 'ab'],
                      'label': {'preference': 'a' if i % 2 else 'b', 'acceptance': [None, None],
                                'comment': '仅挖掘可见的作者解释', 'revision': 1}, 'label_events': []})
    return seal({'schema_version': '1.0', 'role': 'development', 'allowed_uses': ['rubric_learning'],
                 'unit': 'output_set_pair', 'source': {}, 'grouping': {}, 'items': items}, 'dataset_id')


def fixtures():
    data = dataset()
    split = make_split(data)
    source = next(r for r in data['items'] if r['group_id'] in split['discovery_groups'])['pair_id']
    raw = [{'raw_id': 'r1', 'text': '承接明确的情绪', 'when': '正文表达了情绪',
            'check': '检查是否重复询问已知原因', 'abstain': '情绪未明确', 'source_pair_ids': [source]}]
    pool = clean_rules(raw, data, split)
    rule_id = pool['rules'][0]['rule_id']
    rows = [{'pair_id': r['pair_id'], 'rule_id': rule_id, 'order': order, 'repeat': 0,
             'decision': r['label']['preference']} for r in data['items']
            if r['group_id'] in split['selection_groups'] for order in ['ab', 'ba']]
    matrix = seal({'dataset_id': data['dataset_id'], 'split_id': split['split_id'], 'pool_id': pool['pool_id'],
                   'mode': 'dry', 'repetitions': 1, 'rows': rows}, 'matrix_id')
    return data, split, raw, pool, matrix


class AutoRubricTests(unittest.TestCase):
    def test_restricted_data_and_tampering_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'data.json'
            data = dataset()
            write_json(path, data)
            self.assertEqual(read_dataset(path), data)
            data['items'][0]['label']['preference'] = 'b'
            data['role'] = 'restricted_test'
            write_json(path, data)
            with self.assertRaises(ValueError):
                read_dataset(path)
            data.pop('dataset_id')
            write_json(path, seal(data, 'dataset_id'))
            with self.assertRaises(ValueError):
                read_dataset(path)

    def test_discovery_selection_group_boundary_and_rule_provenance(self):
        data, split, raw, _, _ = fixtures()
        self.assertFalse(set(split['discovery_groups']) & set(split['selection_groups']))
        bad = deepcopy(split)
        bad['selection_groups'].append(bad['discovery_groups'][0])
        bad.pop('split_id')
        with self.assertRaises(ValueError):
            check_split(data, seal(bad, 'split_id'))
        raw[0]['source_pair_ids'] = [next(r['pair_id'] for r in data['items'] if r['group_id'] in split['selection_groups'])]
        with self.assertRaises(ValueError):
            clean_rules(raw, data, split)

    def test_exact_dedup_merges_provenance(self):
        data, split, raw, _, _ = fixtures()
        other = deepcopy(raw[0])
        other['source_pair_ids'] = [r['pair_id'] for r in data['items'] if r['group_id'] in split['discovery_groups']][-1:]
        pool = clean_rules([raw[0], other], data, split)
        self.assertEqual(len(pool['rules']), 1)
        self.assertEqual(len(pool['rules'][0]['source_pair_ids']), 2)
        self.assertEqual(len(pool['merges']), 1)

    def test_admission_gate_is_complete_versioned_and_does_not_rewrite_rules(self):
        _, _, _, pool, _ = fixtures()
        review = {'source_pool_id': pool['pool_id'], 'decisions': [{'rule_id': pool['rules'][0]['rule_id'],
                   'decision': 'keep_candidate', 'reason': 'supported by discovery evidence'}]}
        result = screen(pool, review)
        self.assertEqual(result['rules'], pool['rules'])
        self.assertEqual(result['parent_pool_id'], pool['pool_id'])
        self.assertTrue(result['empirical_validation_required'])
        review['decisions'][0]['decision'] = 'quarantine'
        result = screen(pool, review)
        self.assertEqual(result['rules'], [])
        self.assertEqual(result['quarantined_rules'], pool['rules'])
        review['decisions'] = []
        with self.assertRaises(ValueError):
            screen(pool, review)

    def test_explicit_group_manifest_is_version_bound_and_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_dataset(dataset(), root / 'data')
            data = read_dataset(root / 'data/dataset.json')
            manifest = {'dataset_id': data['dataset_id'], 'groups': [
                {'group_id': 'joined', 'reason': 'same event chain', 'cases': [r['case_id'] for r in data['items']]}]}
            write_json(root / 'groups.json', manifest)
            apply_groups(root / 'data/dataset.json', root / 'groups.json', root / 'grouped')
            result = read_dataset(root / 'grouped/dataset.json')
            self.assertEqual({r['group_id'] for r in result['items']}, {'joined'})
            self.assertEqual(result['parent_dataset_id'], data['dataset_id'])
            manifest['groups'][0]['cases'].pop()
            write_json(root / 'groups.json', manifest)
            with self.assertRaises(ValueError):
                apply_groups(root / 'data/dataset.json', root / 'groups.json', root / 'bad')

    def test_split_balances_decisive_group_presence_without_using_direction(self):
        data = dataset()
        for row in data['items']:
            if row['group_id'] in {'g0', 'g1', 'g2'}:
                row['label']['preference'] = 'tie'
        split = make_split(data)
        decisive = {r['group_id'] for r in data['items'] if r['label']['preference'] in {'a', 'b'}}
        self.assertGreaterEqual(len(set(split['selection_groups']) & decisive), 2)
        self.assertGreaterEqual(len(set(split['discovery_groups']) & decisive), 1)
        switched = deepcopy(data)
        for row in switched['items']:
            if row['label']['preference'] in {'a', 'b'}:
                row['label']['preference'] = 'b' if row['label']['preference'] == 'a' else 'a'
        self.assertEqual(make_split(switched)['discovery_groups'], split['discovery_groups'])

    def test_judge_plan_cannot_see_labels_explanations_or_source_examples(self):
        data, split, _, pool, _ = fixtures()
        jobs = matrix_plan(data, split, pool)
        for row in jobs['jobs']:
            value = json.dumps(row['payload'], ensure_ascii=False)
            self.assertNotIn('作者解释', value)
            self.assertNotIn('source_pair_ids', value)
            self.assertNotIn('preference', value)
        mining = discovery_plan(data, split)
        self.assertTrue(all(j['payload']['pair_id'] in {
            r['pair_id'] for r in data['items'] if r['group_id'] in split['discovery_groups']} for j in mining['jobs']))

    def test_baselines_keep_unit_and_blind_author_labels(self):
        data, split, _, _, _ = fixtures()
        frozen = baseline_plan(data, split, Path(__file__).with_name('judge_rubric.md'))
        selection_count = sum(r['group_id'] in split['selection_groups'] for r in data['items'])
        self.assertEqual(len(frozen['jobs']), selection_count * 4)
        for task in frozen['jobs']:
            self.assertEqual(len(task['payload']['rules']), 0 if task['rule_id'] == 'direct' else 4)
            payload = json.dumps(task['payload'], ensure_ascii=False)
            self.assertNotIn('author_preference', payload)
            self.assertNotIn('作者解释', payload)
        with tempfile.TemporaryDirectory() as tmp:
            execute(frozen, Path(tmp), max_provider_calls=len(frozen['jobs']))
            matrix = collect_results(frozen, Path(tmp))
            self.assertEqual(len(matrix['rows']), len(frozen['jobs']))

    def test_matrix_rejects_missing_duplicates_and_position_disagreement_abstains(self):
        data, split, _, pool, matrix = fixtures()
        bad = deepcopy(matrix)
        bad['rows'].pop()
        bad.pop('matrix_id')
        with self.assertRaises(ValueError):
            normalize_matrix(data, split, pool, seal(bad, 'matrix_id'))
        bad = deepcopy(matrix)
        bad['rows'][0]['decision'] = 'a' if bad['rows'][0]['decision'] == 'b' else 'b'
        bad.pop('matrix_id')
        normalized, stats = normalize_matrix(data, split, pool, seal(bad, 'matrix_id'))
        row = bad['rows'][0]
        self.assertEqual(normalized[row['pair_id'], row['rule_id']], 'abstain')
        self.assertLess(stats[row['rule_id']]['order_consistency'], 1)
        self.assertIsNone(stats[row['rule_id']]['repetition_consistency'])

    def test_abstentions_remain_in_accuracy_denominator(self):
        items = dataset()['items'][:2]
        matrix = {(r['pair_id'], 'r'): 'abstain' for r in items}
        matrix[items[0]['pair_id'], 'r'] = items[0]['label']['preference']
        report = metrics(items, ['r'], matrix)
        self.assertEqual(report['accuracy_all'], .5)
        self.assertEqual(report['accuracy_answered'], 1)
        self.assertEqual(report['coverage'], .5)
        self.assertEqual(prediction(items[0]['pair_id'], [], matrix), 'abstain')

    def test_200_bootstraps_reproducible_group_safe_and_never_release(self):
        data, split, _, pool, matrix = fixtures()
        result = select(data, split, pool, matrix)
        self.assertEqual(result, select(data, split, pool, matrix))
        self.assertEqual(len(result['bootstrap_runs']), 200)
        self.assertEqual(result['final']['selected'], [pool['rules'][0]['rule_id']])
        self.assertTrue(any(len(r['sampled_groups']) > len(set(r['sampled_groups'])) for r in result['bootstrap_runs']))
        for row in result['bootstrap_runs']:
            combined = [g for fold in row['fold_groups'] for g in fold]
            self.assertEqual(len(combined), len(set(combined)))
        self.assertFalse(result['quality_evidence'])
        self.assertEqual(result['status'], 'candidate')
        self.assertTrue(result['release_blockers'])

    def test_review_import_maps_left_to_identity_and_rejects_stale_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = dataset()
            data['items'][0]['label']['preference'] = None
            save_dataset(data, root / 'original')
            review = load(root / 'original/review_bundle.json')
            item = review['items'][0]
            submission = {'schema_version': '1.0', 'bundle_id': review['bundle_id'], 'items': [{
                'case_id': item['case_id'], 'question_ids': [q['question_id'] for q in item['options']],
                'acceptance': [None, None], 'preference': 'left', 'comment': ''}]}
            write_json(root / 'submission.json', submission)
            import_review(root / 'original/dataset.json', root / 'original/review_bundle.json',
                          root / 'submission.json', root / 'updated')
            updated = read_dataset(root / 'updated/dataset.json')
            expected = 'a' if item['options'][0]['question_id'].endswith('a') else 'b'
            self.assertEqual(updated['items'][0]['label']['preference'], expected)
            self.assertEqual(updated['items'][0]['label']['acceptance'], [None, None])
            self.assertEqual(updated['items'][0]['label']['revision'], 2)
            with self.assertRaises(ValueError):
                import_review(root / 'updated/dataset.json', root / 'original/review_bundle.json',
                              root / 'submission.json', root / 'stale')

    def test_model_cannot_invent_evidence_or_rule_sources(self):
        data, split, _, pool, _ = fixtures()
        task = matrix_plan(data, split, pool)['jobs'][0]
        with self.assertRaises(ValueError):
            validate_result(task, json.dumps({'winner': 'left', 'reason': '好', 'source_quote': '不存在',
                                              'left_quote': '', 'right_quote': ''}))
        task = discovery_plan(data, split)['jobs'][0]
        raw = {'rules': [{'raw_id': 'x', 'text': 'x', 'when': 'x', 'check': 'x', 'abstain': 'x', 'source_pair_ids': ['invented']}]}
        with self.assertRaises(ValueError):
            validate_result(task, json.dumps(raw))

    def test_cleaning_has_source_evidence_and_no_fifteen_rule_quota(self):
        data, split, raw, _, _ = fixtures()
        rules = [{**raw[0], 'raw_id': f'r{n}', 'text': f'候选要求{n}'} for n in range(16)]
        frozen = cleaning_plan(data, split, rules)
        task = frozen['jobs'][0]
        self.assertTrue(frozen['labels_in_prompt'])
        self.assertEqual({r['pair_id'] for r in task['payload']['supporting_pairs']}, set(raw[0]['source_pair_ids']))
        self.assertEqual(set(task['payload']['supporting_pairs'][0]['outputs']), {'a', 'b'})
        self.assertEqual(len(frozen['jobs']), 6)
        response = dry_result(task)
        response['rules'] = rules
        self.assertEqual(len(validate_result(task, json.dumps(response))['rules']), 16)
        response['changes'].pop()
        with self.assertRaises(ValueError):
            validate_result(task, json.dumps(response))

    def test_malformed_rule_items_fail_validation_cleanly(self):
        data, split, _, _, _ = fixtures()
        task = discovery_plan(data, split)['jobs'][0]
        self.assertEqual(set(task['payload']['outputs']), {'a', 'b'})
        for value in [[], {'rules': [None]}, {'rules': [{'raw_id': []}]}]:
            with self.assertRaises(ValueError):
                validate_result(task, json.dumps(value))

    def test_dry_roundtrip_resume_and_absolute_dispatch_cap(self):
        data, split, raw, pool, _ = fixtures()
        frozen = matrix_plan(data, split, pool)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            state = execute(frozen, out / 'complete', max_provider_calls=len(frozen['jobs']))
            self.assertEqual(state['status'], 'completed')
            self.assertEqual(state['new_live_provider_requests'], 0)
            repeated = execute(frozen, out / 'complete', max_provider_calls=len(frozen['jobs']))
            self.assertEqual(repeated['provider_attempts'], state['provider_attempts'])
            matrix = collect_results(frozen, out / 'complete')
            normalized, _ = normalize_matrix(data, split, pool, matrix)
            self.assertEqual(set(normalized.values()), {'abstain'})
            limited = execute(frozen, out / 'limited', max_provider_calls=1)
            self.assertEqual(limited['provider_attempts'], 1)
            self.assertEqual(limited['status'], 'incomplete')
            with self.assertRaises(ValueError):
                execute(frozen, out / 'limited', max_provider_calls=2)

    def test_run_lock_prevents_concurrent_budget_reuse(self):
        data, split, _, _, _ = fixtures()
        frozen = discovery_plan(data, split)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / 'run.lock').write_text('existing-process')
            with self.assertRaises(FileExistsError):
                execute(frozen, out, max_provider_calls=3)
            self.assertEqual((out / 'run.lock').read_text(), 'existing-process')

    def test_discovery_rule_ids_are_unique_across_tasks(self):
        data, split, _, _, _ = fixtures()
        frozen = discovery_plan(data, split)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            execute(frozen, out, max_provider_calls=len(frozen['jobs']))
            collected = collect_results(frozen, out)
            self.assertEqual(len({r['raw_id'] for r in collected['rules']}), len(frozen['jobs']))
            cleaned = cleaning_plan(data, split, collected['rules'])
            self.assertEqual(len(cleaned['jobs']), 3)

    def test_semantic_merge_preserves_sources_and_rejects_missing_members(self):
        data, split, raw, _, _ = fixtures()
        sources = [r['pair_id'] for r in data['items'] if r['group_id'] in split['discovery_groups']]
        other = {**raw[0], 'raw_id': 'r2', 'source_pair_ids': [sources[-1]]}
        frozen = merge_plan(data, split, [raw[0], other])
        task = frozen['jobs'][0]
        value = {'groups': [{'representative_id': 'r000', 'member_ids': ['r000', 'r001'], 'reason': 'same criterion'}]}
        self.assertEqual(validate_result(task, json.dumps(value)), value)
        value['groups'][0]['member_ids'].pop()
        with self.assertRaises(ValueError):
            validate_result(task, json.dumps(value))

    def test_provider_retries_cannot_exceed_budget(self):
        data, split, _, _, _ = fixtures()
        frozen = discovery_plan(data, split)
        from ai import client
        dispatched = []
        async def failed_provider(url, payload):
            dispatched.append(payload)
            return {'choices': [{'message': {'content': ''}}]}
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', {'AI_API_KEY': 'synthetic-test'}), \
                patch.object(client, 'AI_API_KEY', 'synthetic-test'), patch.object(client, 'AI_MODEL', 'deepseek-v4-flash'), \
                patch.object(client, '_post_chat', failed_provider):
            # "live" exercises the transport wrapper, but the transport is a local fake.
            result = execute(frozen, Path(tmp), mode='live', max_provider_calls=2)
            self.assertEqual(result['provider_attempts'], 2)
            self.assertEqual(len(dispatched), 2)
            self.assertEqual(result['status'], 'incomplete')


class ExportTests(unittest.TestCase):
    def example(self):
        questions = [{'id': 'a', 'generation_id': 'g1', 'text': '旧问题'},
                     {'id': 'b', 'generation_id': 'g2', 'text': '新问题'}]
        guidances = [{'id': q['generation_id'], 'generation_snapshot': {'content': '原始正文', 'record_revision': 0,
                      'output_ids': [q['id']], 'outputs': [q]}} for q in questions]
        events = [{'id': 'e', 'created_at': '2026-11-16', 'record_id': 'r', 'question_index': 0,
                   'action': 'regenerate', 'status': 'succeeded', 'source_question': questions[0],
                   'result_question': questions[1], 'request': {'rating': 'rejected', 'comment': ''},
                   'comparison': 'new', 'comparison_history': [], 'revision': 1}]
        return guidances, events

    def test_comparison_is_relative_and_missing_acceptance_stays_missing(self):
        guidances, events = self.example()
        items, blocked = normalize(guidances, events, {})
        self.assertEqual(blocked, [])
        self.assertEqual(items[0]['label']['preference'], 'b')
        self.assertEqual(items[0]['label']['acceptance'], ['rejected', None])
        self.assertEqual(items[0]['unit'], 'single_question')
        events[0]['comparison'] = None
        self.assertIsNone(normalize(guidances, events, {})[0][0]['label']['preference'])

    def test_missing_changed_or_added_facts_are_quarantined(self):
        guidances, events = self.example()
        events[0]['request']['comment'] = '补充一个新事实'
        self.assertEqual(normalize(guidances, events, {})[1][0]['reason'], 'feedback_comment_requires_new_fact_review')
        self.assertEqual(len(normalize(guidances, events, {'reviewed_feedback_context_ids': ['e']})[0]), 1)
        events[0]['request']['comment'] = ''
        guidances[1]['generation_snapshot']['record_revision'] = 1
        self.assertEqual(normalize(guidances, events, {})[1][0]['reason'], 'diary_changed_between_generations')
        guidances[0]['generation_snapshot'] = None
        self.assertEqual(normalize(guidances, events, {})[1][0]['reason'], 'missing_generation_snapshot')


if __name__ == '__main__':
    unittest.main()
