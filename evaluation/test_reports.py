"""Regression coverage for metric units, privacy, frozen inputs and comparisons."""
import copy
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from feedback_report import build_report, snapshot
from feedback_metrics import latency, summarize_feedback, usage_totals
from regression import compare, read_bundle, EXPECTED_IDS
from review import load
from run import file_hash, write_json


def usage(tokens=15, calls=1):
    return {'trace_id': 'initial', 'elapsed_ms': 20, 'usage_summary': {
        'provider_attempts': calls, 'known_total_tokens': tokens, 'usage_unknown_attempts': 0}}


def event(identifier='event', rating='rejected', action='rejected', status='recorded', **extra):
    return {'id': identifier, 'action': action, 'status': status, 'created_at': '2026-11-16T00:00:00',
            'request': {'rating': rating}, 'source_question': {'id': 'q1'}, **extra}


class MetricTests(unittest.TestCase):
    def setUp(self):
        self.guidances = [{'id': 'g1', 'questions': [{'id': 'q1'}, {'id': 'q2'}]}]

    def test_latest_explicit_rating_and_neutral_regeneration(self):
        events = [event('a'), event('b', rating='accepted', action='accepted'),
                  event('c', rating=None, action='regenerate', status='succeeded', metrics=usage())]
        result = summarize_feedback(self.guidances, events)
        self.assertEqual(result['rated_questions'], 1)
        self.assertEqual(result['accepted_questions'], 1)
        self.assertEqual(result['rating_coverage'], .5)

    def test_clones_do_not_double_count_questions_or_initial_calls(self):
        self.guidances[0]['questions'][0]['generation_metrics'] = usage()
        self.guidances[0]['questions'][1]['generation_metrics'] = usage()
        self.guidances.append({'id': 'g2', 'questions': copy.deepcopy(self.guidances[0]['questions'])})
        result = summarize_feedback(self.guidances, [])
        self.assertEqual(result['question_count'], 2)
        self.assertEqual(result['initial_generation']['total_tokens'], 15)
        self.assertEqual(result['initial_generation']['provider_attempts'], 1)

    def test_conflicting_initial_usage_excluded_from_known_totals(self):
        self.guidances[0]['questions'][0]['generation_metrics'] = usage()
        self.guidances[0]['questions'][1]['generation_metrics'] = usage(99)
        result = summarize_feedback(self.guidances, [])['initial_generation']
        self.assertIsNone(result['total_tokens'])
        self.assertEqual(result['known_total_tokens'], 0)
        self.assertEqual(result['incomplete_operations'], 1)
        self.assertEqual(result['latency_ms']['observations'], 0)

    def test_failed_costs_and_pending_are_retained(self):
        result = summarize_feedback(self.guidances, [
            event('a', action='regenerate', status='failed', metrics=usage()),
            event('b', action='regenerate', status='pending')])
        self.assertEqual(result['known_total_tokens'], 15)
        self.assertIsNone(result['total_tokens'])
        self.assertEqual(result['regeneration_failure_rate_among_finished'], 1)
        self.assertEqual(result['latency_ms']['observations'], 1)

    def test_missing_and_malformed_usage_stays_unknown(self):
        self.assertIsNone(usage_totals([None])['total_tokens'])
        self.assertIsNone(usage_totals([{'usage_summary': {'unexpected': 10}}])['total_tokens'])
        metric = usage()
        metric['usage_summary']['usage_unknown_attempts'] = 1
        self.assertIsNone(usage_totals([metric])['total_tokens'])
        self.assertEqual(usage_totals([])['total_tokens'], 0)

    def test_empty_feedback_has_no_acceptance_rate(self):
        result = summarize_feedback(self.guidances, [])
        self.assertIsNone(result['acceptance_rate_among_rated'])
        self.assertIsNone(result['new_preferred_rate_among_compared'])
        self.assertIsNone(result['initial_generation']['total_tokens'])

    def test_orphan_and_comparison_revisions_have_distinct_units(self):
        events = [event('a', source_question={'id': 'deleted'}),
                  event('b', action='regenerate', status='succeeded', comparison='old',
                        comparison_history=[{'choice': 'new'}, {'choice': 'old'}], metrics=usage())]
        result = summarize_feedback(self.guidances, events)
        self.assertEqual(result['orphan_rated_questions'], 1)
        self.assertEqual(result['rated_questions'], 1)
        self.assertEqual(result['comparison_submissions'], 2)
        self.assertEqual(result['comparison_count'], 1)
        self.assertEqual(result['comparisons']['old'], 1)

    def test_latency_excludes_non_finite_values(self):
        self.assertEqual(latency([1, 2, 3, None, True, -1, float('nan'), float('inf')]),
                         {'observations': 3, 'median': 2, 'p95_nearest_rank': 3})


class SnapshotTests(unittest.TestCase):
    def test_account_scoping_privacy_readonly_and_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / 'test.db'
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.executescript('''
                    CREATE TABLE users(id TEXT);
                    INSERT INTO users VALUES ('a'),('b');
                    CREATE TABLE think_guidances(id TEXT,user_id TEXT,created_at TEXT,questions TEXT);
                    CREATE TABLE guidance_feedback_events(
                        id TEXT,user_id TEXT,guidance_id TEXT,record_id TEXT,action TEXT,status TEXT,
                        request TEXT,source_question TEXT,result_guidance_id TEXT,comparison TEXT,
                        comparison_history TEXT,metrics TEXT,error_code TEXT,client_elapsed_ms INTEGER,created_at TEXT);
                ''')
                question = {'id': 'q1', 'text': 'PRIVATE QUESTION', 'answer': 'PRIVATE ANSWER', 'generation_metrics': usage()}
                connection.execute('INSERT INTO think_guidances VALUES (?,?,?,?)', ('g1', 'a', '2026-11-16', json.dumps([question])))
                connection.execute('INSERT INTO think_guidances VALUES (?,?,?,?)', ('g2', 'b', '2026-11-16', json.dumps([{'id': 'OTHER ACCOUNT'}])))
                connection.execute('INSERT INTO guidance_feedback_events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (
                    'e', 'a', 'g1', 'r1', 'accepted', 'recorded', json.dumps({'rating': 'accepted', 'comment': 'PRIVATE COMMENT'}),
                    json.dumps(question), None, None, '[]', None, None, None, '2026-11-16'))
            before = file_hash(database)
            data = snapshot(database)
            self.assertEqual(data['user_id'], 'a')
            self.assertNotIn('PRIVATE', json.dumps(data))
            self.assertNotIn('OTHER ACCOUNT', json.dumps(data))
            self.assertEqual(file_hash(database), before)
            first = build_report(data, root / 'first', database)
            second = build_report(load(root / 'first/snapshot.json'), root / 'second')
            self.assertEqual(first, second)
            self.assertEqual(first['acceptance_rate_among_rated'], 1)
            self.assertEqual(snapshot(database, 'b')['events'], [])
            with self.assertRaises(ValueError):
                snapshot(database, 'missing')
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute("INSERT INTO guidance_feedback_events(id,user_id) VALUES ('second','b')")
            with self.assertRaises(ValueError):
                snapshot(database)


class RegressionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.bundle, self.run = self.root / 'bundle', self.root / 'run'
        self.bundle.mkdir()
        (self.run / 'cases').mkdir(parents=True)
        self.old = {'text': '原问题？', 'style': 'explore'}
        suite = {'schema_version': '1.0', 'role': 'development', 'cases': [
            {'id': case_id, 'content': '测试正文'} for case_id in sorted(EXPECTED_IDS)]}
        baseline = {'template_version': 'test', 'cases': [
            {'case_id': case['id'], 'source_sha256': 'hash', 'questions': [self.old]} for case in suite['cases']]}
        for name, data in [('suite.json', suite), ('baseline.json', baseline), ('history.json', {})]:
            write_json(self.bundle / name, data)
        manifest = {'schema_version': '1.0', 'role': 'development', 'files': {
            name: file_hash(self.bundle / name) for name in ['suite.json', 'baseline.json', 'history.json']}}
        write_json(self.bundle / 'manifest.json', manifest)
        write_json(self.run / 'suite.json', suite)
        write_json(self.run / 'run.json', {'mode': 'replay', 'role': 'development', 'status': 'completed',
            'suite_sha256': file_hash(self.bundle / 'suite.json'), 'new_live_provider_requests': 0,
            'generate_template_version': 'current'})
        for case in suite['cases']:
            write_json(self.run / 'cases' / f"{case['id']}.json", {'case_id': case['id'], 'source_sha256': 'hash',
                'response': {'questions': [self.old]}, 'checks': {'expected_status': True}, 'replay_prompt_changed': False})

    def test_unchanged_replay_passes_without_quality_claim(self):
        result = compare(self.bundle, self.run, self.root / 'result')
        self.assertTrue(result['checks_passed'])
        self.assertEqual(result['technical_passes'], 20)
        self.assertIsNone(result['quality']['new_preferred_rate'])

    def test_tampered_bundle_and_input_mismatch_are_rejected(self):
        write_json(self.bundle / 'history.json', {'changed': True})
        with self.assertRaises(ValueError):
            read_bundle(self.bundle)

    def test_run_input_mismatch_is_rejected(self):
        write_json(self.run / 'suite.json', {})
        with self.assertRaises(ValueError):
            compare(self.bundle, self.run, self.root / 'result')

    def test_replay_output_change_and_missing_case_fail(self):
        path = self.run / 'cases/P01.json'
        row = load(path)
        row['response']['questions'][0]['text'] = '变了？'
        write_json(path, row)
        result = compare(self.bundle, self.run, self.root / 'changed')
        self.assertFalse(result['checks_passed'])
        self.assertEqual(result['outputs']['changed'], 1)
        path.unlink()
        result = compare(self.bundle, self.run, self.root / 'missing')
        self.assertFalse(result['checks_passed'])
        self.assertEqual(result['technical_failures'], 1)

    def test_live_review_maps_blinded_preference_and_retains_missing(self):
        metadata = load(self.run / 'run.json')
        metadata['mode'] = 'live'
        write_json(self.run / 'run.json', metadata)
        for case_id in ['P01', 'P02']:
            path = self.run / 'cases' / f'{case_id}.json'
            row = load(path)
            row['response']['questions'][0]['text'] = '新问题？'
            write_json(path, row)
        compare(self.bundle, self.run, self.root / 'first')
        review = load(self.root / 'first/review_bundle.json')
        item = review['items'][0]
        ids = [option['question_id'] for option in item['options']]
        selected = 0 if ids[0].startswith('candidate-') else 1
        submission = {'schema_version': '1.0', 'bundle_id': review['bundle_id'], 'items': [
            {'case_id': item['case_id'], 'question_ids': ids, 'acceptance': [None, None],
             'preference': 'left' if selected == 0 else 'right', 'comment': ''}]}
        write_json(self.root / 'submission.json', submission)
        result = compare(self.bundle, self.run, self.root / 'reviewed', self.root / 'submission.json')
        self.assertEqual(result['quality']['eligible_pairs'], 2)
        self.assertEqual(result['quality']['reviewed'], 1)
        self.assertEqual(result['quality']['preferences'], {'new': 1})


if __name__ == '__main__':
    unittest.main()
