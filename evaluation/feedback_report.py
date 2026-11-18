"""Rebuild an account's feedback report from a read-only SQLite snapshot."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'backend'))
from feedback_metrics import summarize_feedback
from review import digest
from run import file_hash, write_json
from summary_report import percent, write_summary


def snapshot(database, user_id=None):
    captured_at = datetime.now(timezone.utc).isoformat()
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA query_only=ON')
        connection.execute('BEGIN')
        if user_id is None:
            active = connection.execute('SELECT DISTINCT user_id FROM guidance_feedback_events').fetchall()
            if len(active) != 1:
                raise ValueError('Specify --user-id when zero or multiple accounts have feedback')
            user_id = active[0][0]
        if not connection.execute('SELECT id FROM users WHERE id=?', (user_id,)).fetchone():
            raise ValueError('Unknown account')
        guidances = []
        for row in connection.execute('SELECT id,created_at,questions FROM think_guidances WHERE user_id=? ORDER BY created_at,id', (user_id,)):
            questions = json.loads(row['questions'] or '[]')
            guidances.append({'id': row['id'], 'created_at': row['created_at'], 'questions': [
                {key: question[key] for key in ['id', 'generation_metrics'] if key in question} for question in questions]})
        events = []
        columns = 'id,guidance_id,record_id,action,status,request,source_question,result_guidance_id,comparison,comparison_history,metrics,error_code,client_elapsed_ms,created_at'
        for row in connection.execute(f'SELECT {columns} FROM guidance_feedback_events WHERE user_id=? ORDER BY created_at,id', (user_id,)):
            item = dict(row)
            for key in ['request', 'source_question', 'comparison_history', 'metrics']:
                item[key] = json.loads(item[key]) if item[key] is not None else None
            item['request'] = {key: item['request'].get(key) for key in ['rating', 'reason', 'visible_elapsed_ms']}
            item['source_question'] = {'id': item['source_question']['id']}
            item['metrics'] = {key: item['metrics'][key] for key in ['elapsed_ms', 'usage_summary', 'usage_incomplete']
                               if key in item['metrics']} if item['metrics'] else None
            events.append(item)
    return {'schema_version': '1.0', 'captured_at_utc': captured_at,
            'user_id': user_id, 'guidances': guidances, 'events': events}


def build_report(data, output, database=None):
    if data.get('schema_version') != '1.0':
        raise ValueError('Unsupported feedback snapshot schema')
    metrics = summarize_feedback(data['guidances'], data['events'])
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / 'snapshot.json', data)
    write_json(output / 'metrics.json', metrics)
    now = datetime.now(timezone.utc)
    sources = {
        'generated_at_utc': now.isoformat(), 'timezone': 'Asia/Shanghai',
        'snapshot_at_utc': data.get('captured_at_utc'),
        'database': str(database.resolve()) if database else None, 'account_selection': data['user_id'],
        'snapshot_sha256': digest(data), 'snapshot_fields': 'question identities and numeric event metadata',
        'calculator_sha256': file_hash(REPO / 'backend/feedback_metrics.py'), 'reporter_sha256': file_hash(Path(__file__)),
        'population': 'all saved question versions and feedback for the selected account at read snapshot time',
        'denominators': {'acceptance': 'latest explicit rating per saved question identity',
                         'new_preferred': 'latest comparison of each successfully regenerated pair, including ties and both_bad',
                         'failure': 'finished regeneration operations, including failed operations'},
        'initial_usage': 'deduplicated generation trace IDs across questions and cloned guidance versions',
        'latency': 'milliseconds; nearest-rank P95; available observations only',
        'data_limits': ['user-selected feedback population', 'single-account descriptive results',
                        'deleted records are absent', 'display-to-feedback interval includes reading and idle time',
                        'currency requires a tariff', 'initial-generation failures without a saved guidance are outside this snapshot'],
    }
    write_json(output / 'sources.json', sources)
    paired = metrics['comparison_count']
    choices = metrics['comparisons']
    finished = metrics['regeneration_succeeded'] + metrics['regeneration_failed']
    initial = metrics['initial_generation']
    sections = [
        ('作者反馈', ['指标', '结果'], [
            ['愿意回答率', percent(metrics['accepted_questions'], metrics['rated_questions'])],
            ['评价覆盖率', percent(metrics['rated_questions'], metrics['question_count'])],
            ['新版更好', percent(choices['new'], paired)], ['上一版更好', percent(choices['old'], paired)],
            ['差不多 / 两个都不好', f"{choices['tie']} / {choices['both_bad']}"],
            ['比较覆盖率', percent(paired, metrics['regeneration_succeeded'])],
        ], '每个问题采用最新明确评价。新版胜率包含平局和两个都不好。当前结果来自作者主动反馈的样本，适用于观察调整体验；后续新内容上的提升仍需验证。'),
        ('运行与用量', ['指标', '重生成', '本组问题生成'], [
            ['成功 / 失败 / 处理中', f"{metrics['regeneration_succeeded']} / {metrics['regeneration_failed']} / {metrics['regeneration_pending']}", '以已保存的引导版本为范围'],
            ['已结束请求失败率', percent(metrics['regeneration_failed'], finished), '—'],
            ['已记录服务商请求数', metrics['known_provider_attempts'], initial['known_provider_attempts']],
            ['已记录 token', metrics['known_total_tokens'], initial['known_total_tokens']],
            ['完整总 token', metrics['total_tokens'], initial['total_tokens']],
            ['usage 未知请求数', metrics['usage_unknown_attempts'], initial['usage_unknown_attempts']],
            ['用量记录不完整的操作数', metrics['incomplete_regenerations'] + metrics['regeneration_pending'], initial['incomplete_operations']],
            ['耗时中位数 ms', metrics['latency_ms']['median'], initial['latency_ms']['median']],
            ['耗时 P95 ms', metrics['latency_ms']['p95_nearest_rank'], initial['latency_ms']['p95_nearest_rank']],
            ['耗时样本数', metrics['latency_ms']['observations'], initial['latency_ms']['observations']],
        ], '同一生成 trace 被多个问题引用时计一次。部分用量缺失时显示已记录用量，完整总量保持为空。金额待按固定计费口径核算。'),
        ('反馈负担与数据覆盖', ['指标', '结果'], [
            ['已保存反馈事件', metrics['feedback_events']], ['比较提交次数（含修订）', metrics['comparison_submissions']],
            ['展示至反馈间隔中位数 ms', metrics['display_to_feedback_ms']['median']],
            ['客户端等待中位数 ms', metrics['client_wait_ms']['median']],
            ['缺少对应问题的评价数', metrics['orphan_rated_questions']],
            ['生成 trace 元数据冲突数', len(initial['conflicting_trace_ids'])],
        ], '展示至反馈间隔包含阅读和空闲时间。点击重试通过操作ID去重，比较修订保留事件记录。'),
        ('事件记录', ['事件', '操作', '状态', '评价', '比较', '错误'], [
            [item['id'][:8], item['action'], item['status'], item['request'].get('rating'), item.get('comparison'), item.get('error_code')]
            for item in data['events']
        ], '逐事件快照及计算代码指纹保存在 snapshot.json 与 sources.json。'),
    ]
    captured_at = data.get('captured_at_utc')
    snapshot_time = datetime.fromisoformat(captured_at).astimezone(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M') if captured_at else '未记录'
    write_summary(output, 'MindTrace 作者反馈报告',
                  f"快照时间 {snapshot_time}（北京时间），当前账户保存了 {metrics['question_count']} 个问题版本、{metrics['feedback_events']} 条反馈事件。", sections)
    return metrics


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--database', type=Path)
    source.add_argument('--snapshot', type=Path)
    parser.add_argument('--user-id')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.snapshot and args.user_id:
        parser.error('--user-id only applies to --database')
    data = snapshot(args.database, args.user_id) if args.database else json.loads(args.snapshot.read_text(encoding='utf-8'))
    result = build_report(data, args.output.resolve(), args.database)
    print(json.dumps({'output': str(args.output), 'feedback_events': result['feedback_events'], 'rated_questions': result['rated_questions']}, ensure_ascii=False))
