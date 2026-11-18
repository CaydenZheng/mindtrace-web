"""Freeze same-unit direct and fixed-FRCE pairwise control tasks."""
import argparse
from pathlib import Path

from autorubric_data import question_set, read_dataset
from autorubric_jobs import job, plan
from autorubric_select import check_split, seal
from review import digest, load
from run import file_hash, write_json


def prepare(data, split, rubric_path):
    check_split(data, split)
    rubric = rubric_path.read_text(encoding='utf-8')
    dimensions = []
    for line in rubric.splitlines():
        cells = [cell.strip() for cell in line.split('|')[1:-1]]
        if len(cells) == 4 and cells[0][:1] in {'F', 'R', 'C', 'E'}:
            dimensions.append({'text': cells[0], 'when': '比较两组日记反思提问',
                'check': f'低质量表现为{cells[1]}。中间表现为{cells[2]}。高质量表现为{cells[3]}。',
                'abstain': '材料不足以判断该维度时保留不确定性'})
    if len(dimensions) != 4:
        raise ValueError('Expected the four frozen FORCE dimensions')
    arms = {'direct': [], 'fixed_frce': dimensions}
    tasks = []
    for item in data['items']:
        if item['group_id'] not in split['selection_groups']:
            continue
        for arm, rules in arms.items():
            for order in ['ab', 'ba']:
                options = item['options'] if order == 'ab' else item['options'][::-1]
                task = job('judge', {'input': item['input'],
                    'left': question_set(options[0]['questions']), 'right': question_set(options[1]['questions']), 'rules': rules})
                if arm == 'direct':
                    task.pop('job_id')
                    task['system'] = task['system'].replace('只按给定规则比较左侧和右侧完整输出。',
                        '比较两组日记反思提问，判断哪组更适合作者回答并推进思考。')
                    task = seal(task, 'job_id')
                tasks.append({'task_id': digest([task['job_id'], item['pair_id'], arm, order]),
                              'pair_id': item['pair_id'], 'rule_id': arm, 'order': order, 'repeat': 0, **task})
    return plan('comparison', data, split, tasks, labels_in_prompt=False, repetitions=1,
                pool_id=digest(arms), arms=arms, rubric_source_sha256=file_hash(rubric_path),
                adaptation='Original F/R/C/E criteria used for whole-output pairwise comparison',
                proposed_provider_attempt_cap=len(tasks) + 10)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--split', type=Path, required=True)
    parser.add_argument('--rubric', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Use a fresh output path')
    result = prepare(read_dataset(args.dataset), load(args.split), args.rubric)
    write_json(args.output, result)
    print({'tasks': result['task_count'], 'proposed_attempt_cap': result['proposed_provider_attempt_cap']})
