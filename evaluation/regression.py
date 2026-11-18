"""Freeze the existing 20 development cases and compare reproducible route runs."""
import argparse
from collections import Counter
import hashlib
from pathlib import Path
import subprocess
import sys

from review import digest, jsonl, load, render, validate_annotations
from run import file_hash, write_json
from summary_report import percent, write_summary

RUNS = {'3.2': ['pilot-20261114-02', 'baseline-20261114-01'],
        '3.3': ['candidate-20261115-01'], '3.4': ['candidate34-20261115-01']}
EXPECTED_IDS = {f'{prefix}{index:02d}' for prefix in ['P', 'I'] for index in range(1, 11)}


def questions(response):
    return [{key: question.get(key) for key in ['text', 'style']}
            for question in response.get('questions', [])]


def prepare(archive, output, version='3.2'):
    dataset = jsonl(archive / 'dataset.jsonl')
    manifest = load(archive / 'manifest.json')
    dataset_hash = file_hash(archive / 'dataset.jsonl')
    if dataset_hash != manifest['dataset_sha256']:
        raise ValueError('Dataset hash differs from the existing archive manifest')
    cases = {row['case_id']: row for row in dataset}
    if set(cases) != EXPECTED_IDS or len(dataset) != 20:
        raise ValueError('Expected exactly the existing P01–P10 / I01–I10 development cases')
    source_hashes = {'dataset.jsonl': dataset_hash}
    saved = {}
    for run_id in RUNS[version]:
        folder = archive / 'runs' / run_id
        metadata = load(folder / 'run.json')
        if (not metadata['finished'] or metadata['template_version'] != version
                or metadata['dataset_sha256'] != dataset_hash
                or metadata['runner_sha256'] != file_hash(folder / 'runner_source.py')):
            raise ValueError('Historical run provenance mismatch')
        source_hashes[f'runs/{run_id}/run.json'] = file_hash(folder / 'run.json')
        source_hashes[f'runs/{run_id}/runner_source.py'] = file_hash(folder / 'runner_source.py')
        for case_id in metadata['completed_cases']:
            if case_id in saved or case_id not in cases:
                raise ValueError('Historical case duplication or unexpected identity')
            saved[case_id] = load(folder / f'{case_id}.json')
            source_hashes[f'runs/{run_id}/{case_id}.json'] = file_hash(folder / f'{case_id}.json')
    if set(saved) != EXPECTED_IDS:
        raise ValueError('Incomplete historical run')
    suite_cases, baseline_cases = [], []
    for case_id in sorted(cases):
        case, old = cases[case_id], saved[case_id]
        record = case['record_create']
        content_hash = hashlib.sha256(record['content'].encode()).hexdigest()
        if (content_hash != case['content_sha256'] or old['source_content_sha256'] != content_hash
                or not old['stored_content_matches_input']
                or old['initial_state'] != {'record_count': 1, 'guidance_count': 0, 'empty_memory': True, 'preferences': {}}):
            raise ValueError(f'Source or context mismatch in {case_id}')
        responses = []
        for call in old['transport_calls']:
            if (call['status'] != 'response_received' or not call['prompt_matches_isolated_case']
                    or f"<record>\n{record['content']}\n</record>" not in call['request']['messages'][1]['content']):
                raise ValueError(f'Cannot replay this archived transport in {case_id}')
            responses.append({'messages_sha256': digest(call['request']['messages']), 'response': {
                'model': call['provider_model'], 'choices': [{'message': {'content': call['content']},
                'finish_reason': call['finish_reason']}], 'usage': call.get('usage')}})
        suite_cases.append({'id': case_id, 'task': 'generate', **record, 'profile': {}, 'preferences': {}, 'history': [],
                            'expected_status': old['http_status'], 'expected_fallback': old['evaluation']['fallback_used'],
                            'expected_persisted': True, 'replay_responses': responses})
        baseline_cases.append({'case_id': case_id, 'source_sha256': content_hash, 'run_id': old['run_id'],
                               'http_status': old['http_status'], 'fallback': old['evaluation']['fallback_used'],
                               'questions': questions(old['application_response'])})
    suite = {'schema_version': '1.0', 'role': 'development', 'allowed_uses': ['evaluation', 'regression'], 'cases': suite_cases}
    baseline = {'schema_version': '1.0', 'template_version': version, 'cases': baseline_cases}
    # Retain the original annotation units and times rather than relabeling new outputs.
    history = {name: load(archive / 'evaluation' / name) for name in ['metrics.json']}
    history['annotations'] = jsonl(archive / 'evaluation/annotations.jsonl')
    history['questions'] = jsonl(archive / 'evaluation/questions.jsonl')
    for name in ['metrics.json', 'annotations.jsonl', 'questions.jsonl']:
        source_hashes[f'evaluation/{name}'] = file_hash(archive / 'evaluation' / name)
    output.mkdir(parents=True, exist_ok=False)
    for name, data in [('suite.json', suite), ('baseline.json', baseline), ('history.json', history)]:
        write_json(output / name, data)
    write_json(output / 'manifest.json', {'schema_version': '1.0', 'role': 'development',
        'source_archive': str(archive.resolve()), 'source_sha256': source_hashes,
        'files': {name: file_hash(output / name) for name in ['suite.json', 'baseline.json', 'history.json']},
        'scope': 'Fixed, previously used development cases; descriptive regression, personal author target'})
    return {'cases': len(suite_cases), 'baseline_version': version, 'output': str(output)}


def read_bundle(folder):
    manifest = load(folder / 'manifest.json')
    if manifest.get('role') != 'development' or manifest.get('schema_version') != '1.0':
        raise ValueError('Expected a frozen development bundle')
    required = ['suite.json', 'baseline.json', 'history.json']
    if set(manifest.get('files', {})) != set(required):
        raise ValueError('Incomplete bundle manifest')
    for name in required:
        if file_hash(folder / name) != manifest['files'][name]:
            raise ValueError(f'Frozen bundle changed: {name}')
    suite, baseline = load(folder / 'suite.json'), load(folder / 'baseline.json')
    if suite['role'] != 'development' or {c['id'] for c in suite['cases']} != EXPECTED_IDS or len(suite['cases']) != 20:
        raise ValueError('Invalid development case set')
    return suite, baseline, manifest


def compare(bundle_dir, run_dir, output, submission=None):
    suite, baseline, manifest = read_bundle(bundle_dir)
    run = load(run_dir / 'run.json')
    if run['suite_sha256'] != manifest['files']['suite.json'] or file_hash(run_dir / 'suite.json') != run['suite_sha256']:
        raise ValueError('Run input differs from frozen suite')
    if run['mode'] not in {'live', 'replay'} or run['role'] != 'development':
        raise ValueError('Only development live/replay outputs can be compared')
    by_id = {case['id']: case for case in suite['cases']}
    results, items, candidate_ids = [], [], {}
    source_hashes = {'run.json': file_hash(run_dir / 'run.json')}
    for old in baseline['cases']:
        case_id = old['case_id']
        path = run_dir / 'cases' / f'{case_id}.json'
        if not path.exists():
            results.append({'case_id': case_id, 'technical_pass': False, 'change': 'missing', 'prompt_changed': None})
            continue
        row = load(path)
        source_hashes[f'cases/{case_id}.json'] = file_hash(path)
        if row['case_id'] != case_id or row['source_sha256'] != old['source_sha256']:
            raise ValueError(f'Case identity or input mismatch: {case_id}')
        current = questions(row['response'])
        changed = current != old['questions']
        technical_pass = bool(row['checks']) and all(row['checks'].values())
        results.append({'case_id': case_id, 'technical_pass': technical_pass,
                        'change': 'changed' if changed else 'unchanged',
                        'prompt_changed': row.get('replay_prompt_changed'),
                        'baseline_questions': old['questions'], 'current_questions': current,
                        'failed_checks': [key for key, passed in row['checks'].items() if not passed]})
        if changed and technical_pass and current and old['questions'] and run['mode'] == 'live':
            pair = [{'question_id': 'baseline-' + digest([case_id, old['questions'][0]]), 'text': old['questions'][0]['text']},
                    {'question_id': 'candidate-' + digest([case_id, current[0]]), 'text': current[0]['text']}]
            # A changed extension alone does not create a duplicate main-question comparison.
            if pair[0]['text'] == pair[1]['text']:
                continue
            candidate_ids[case_id] = pair[1]['question_id']
            if int(digest(case_id), 16) % 2:
                pair.reverse()
            items.append({'case_id': case_id, 'content': by_id[case_id]['content'], 'options': pair})
    review = {'schema_version': '1.0', 'role': 'development', 'unit': 'main_question_pair', 'items': items,
              'suite_sha256': run['suite_sha256'], 'run_sha256': source_hashes['run.json']}
    review['bundle_id'] = digest(review)
    author = validate_annotations(review, load(submission)) if submission else None
    preferences = Counter()
    if author:
        for item in author['items']:
            preference = item['preference']
            if preference in {'left', 'right'}:
                selected = item['question_ids'][0 if preference == 'left' else 1]
                preference = 'new' if selected == candidate_ids[item['case_id']] else 'old'
            if preference:
                preferences[preference] += 1
    reviewed = sum(preferences.values())
    counts = Counter(row['change'] for row in results)
    technical = sum(row['technical_pass'] for row in results)
    prompt_changes = sum(row['prompt_changed'] is True for row in results)
    metrics = {'schema_version': '1.0', 'mode': run['mode'], 'role': 'development', 'cases': len(results),
               'technical_passes': technical, 'technical_failures': len(results) - technical,
               'checks_passed': technical == len(results) and run['status'] == 'completed'
                                and (run['mode'] != 'replay' or counts['changed'] == 0),
               'outputs': dict(counts), 'replay_prompt_changes': prompt_changes,
               'new_live_provider_requests': run['new_live_provider_requests'],
               'quality': {'unit': 'changed_main_question_pair', 'eligible_pairs': len(items), 'reviewed': reviewed,
                           'preferences': dict(preferences), 'new_preferred_rate': preferences['new'] / reviewed if reviewed else None,
                           'status': 'author_reviewed' if reviewed else 'unmeasured'}, 'results': results}
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / 'metrics.json', metrics)
    write_json(output / 'review_bundle.json', review)
    if items:
        render(review, output / 'review.html')
    if author:
        write_json(output / 'author_annotations.json', author)
    write_json(output / 'sources.json', {'bundle_manifest': manifest, 'run_directory': str(run_dir.resolve()),
        'run_files_sha256': source_hashes, 'comparison_code_sha256': file_hash(Path(__file__)),
        'author_submission_sha256': file_hash(submission) if submission else None,
        'gate': 'route expectations, trace, persistence, replay sequence and completeness',
        'quality_limit': 'Replay measures compatibility with saved responses. Live changed-main comparisons require author labels.'})
    sections = [
        ('回归结果', ['指标', '结果'], [
            ['技术检查通过', percent(technical, len(results))], ['输出文本与风格一致', counts['unchanged']],
            ['输出发生变化', counts['changed']], ['缺失案例', counts['missing']],
            ['回放提示词发生变化', prompt_changes if run['mode'] == 'replay' else None],
            ['本次新增真实模型请求', metrics['new_live_provider_requests']],
        ], '离线回放将历史服务商响应送入当前业务路由，检查解析、校验、兜底、存储及trace。提示词变化需要真实调用验证其效果。'),
        ('作者评价', ['指标', '结果'], [
            ['变化主问题的比较覆盖', percent(reviewed, len(items))],
            ['新版更好 / 旧版更好', f"{preferences['new']} / {preferences['old']}"],
            ['差不多 / 两个都不好', f"{preferences['tie']} / {preferences['both_bad']}"],
            ['新版偏好率', percent(preferences['new'], reviewed)],
        ], '接受度变化与改进效果由作者评价支持。缺少评价时保持未测量。历史评价及三版指标保存在冻结包 history.json，各自保留评价单位。'),
        ('逐例检查', ['案例', '技术检查', '输出', '提示词变化'], [
            [row['case_id'], '通过' if row['technical_pass'] else '失败', row['change'], row['prompt_changed']] for row in results
        ], '详细输出差异与失败断言见 metrics.json。'),
    ]
    write_summary(output, 'MindTrace 20篇开发集回归报告',
                  f"固定基线模板 {baseline['template_version']}，当前模板 {run['generate_template_version']}，运行模式 {run['mode']}。样本已用于开发，结论范围为当前20篇。", sections)
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    freeze = commands.add_parser('prepare')
    freeze.add_argument('--archive', type=Path, required=True)
    freeze.add_argument('--baseline-version', choices=RUNS, default='3.2')
    for name in ['check', 'compare']:
        command = commands.add_parser(name)
        command.add_argument('--bundle', type=Path, required=True)
        command.add_argument('--output', type=Path, required=True)
        if name == 'compare':
            command.add_argument('--run', type=Path, required=True)
            command.add_argument('--submission', type=Path)
    freeze.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'prepare':
        result = prepare(args.archive, args.output, args.baseline_version)
    else:
        if args.command == 'check':
            read_bundle(args.bundle)
            args.output.mkdir(parents=True, exist_ok=False)
            run_dir = args.output / 'run'
            process = subprocess.run([sys.executable, '-B', str(Path(__file__).with_name('run.py')),
                '--suite', str((args.bundle / 'suite.json').resolve()), '--output', str(run_dir.resolve()),
                '--mode', 'replay', '--max-provider-calls', '60'], check=False)
            result = compare(args.bundle, run_dir, args.output / 'comparison')
            if process.returncode:
                return process.returncode
        else:
            result = compare(args.bundle, args.run, args.output, args.submission)
    print({key: value for key, value in result.items() if key != 'results'})
    return 0 if result.get('checks_passed', True) else 1


if __name__ == '__main__':
    raise SystemExit(main())
