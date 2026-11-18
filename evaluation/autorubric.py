"""CLI for staged Auto Rubrics planning and an entirely offline rehearsal."""
import argparse
from pathlib import Path

from autorubric_data import read_dataset
from autorubric_jobs import (cleaning_plan, collect_results, discovery_plan, execute, matrix_plan, merge_plan)
from autorubric_select import clean_rules, make_split, save_selection, seal, select
from review import load
from run import write_json


def results(run, stage, data, split):
    frozen = load(run / 'plan.json')
    if (frozen['stage'], frozen['dataset_id'], frozen['split_id']) != (stage, data['dataset_id'], split['split_id']):
        raise ValueError('Stage output belongs to another dataset or split')
    return collect_results(frozen, run)


def build_pool(data, split, cleaned):
    pool = clean_rules(cleaned['rules'], data, split)
    pool.pop('pool_id')
    pool['derivation_mode'] = cleaned['mode']
    pool['cleaning_audit'] = cleaned['cleaning_changes']
    return seal(pool, 'pool_id')


def rehearse(data, output):
    output.mkdir(parents=True, exist_ok=False)
    split = make_split(data)
    write_json(output / 'split.json', split)
    discovery = discovery_plan(data, split)
    if not discovery['jobs']:
        raise ValueError('No decisive discovery pairs; author labeling is required')
    execute(discovery, output / 'discovery', max_provider_calls=len(discovery['jobs']))
    raw = results(output / 'discovery', 'discovery', data, split)
    clean = cleaning_plan(data, split, raw['rules'])
    execute(clean, output / 'cleaning', max_provider_calls=len(clean['jobs']))
    cleaned = results(output / 'cleaning', 'cleaning', data, split)
    merge = merge_plan(data, split, cleaned['rules'])
    execute(merge, output / 'merging', max_provider_calls=len(merge['jobs']))
    cleaned = results(output / 'merging', 'cleaning_merge', data, split)
    pool = build_pool(data, split, cleaned)
    write_json(output / 'pool.json', pool)
    jobs = matrix_plan(data, split, pool)
    execute(jobs, output / 'matrix-run', max_provider_calls=max(1, len(jobs['jobs'])))
    matrix = collect_results(jobs, output / 'matrix-run')
    write_json(output / 'matrix.json', matrix)
    selection = select(data, split, pool, matrix)
    save_selection(selection, output / 'selection')
    write_json(output / 'completion.json', {'mode': 'dry', 'new_provider_calls': 0,
               'quality_evidence': False, 'discovery_jobs': len(discovery['jobs']),
               'matrix_jobs': len(jobs['jobs']), 'bootstrap_repetitions': 200,
               'selected_rules': len(selection['final']['selected']),
               'note': 'Stub judges abstain. Zero selected rules is the expected offline result.'})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['split', 'discovery-plan', 'cleaning-plan', 'merge-plan', 'pool', 'matrix-plan', 'collect', 'dry-pipeline'])
    parser.add_argument('--dataset', type=Path)
    parser.add_argument('--split', type=Path)
    parser.add_argument('--pool', type=Path)
    parser.add_argument('--run', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Use a new output path to preserve frozen artifacts')
    if args.command == 'collect':
        if not args.run:
            parser.error('--run is required')
        result = collect_results(load(args.run / 'plan.json'), args.run)
    else:
        if not args.dataset:
            parser.error('--dataset is required')
        data = read_dataset(args.dataset)
        if args.command == 'dry-pipeline':
            rehearse(data, args.output)
            print({'status': 'offline_rehearsal_completed', 'new_provider_calls': 0})
            raise SystemExit(0)
        if args.command == 'split':
            result = make_split(data)
        else:
            if not args.split:
                parser.error('--split is required')
            split = load(args.split)
            if args.command == 'discovery-plan':
                result = discovery_plan(data, split)
            elif args.command == 'cleaning-plan':
                if not args.run:
                    parser.error('--run is required')
                raw = results(args.run, 'discovery', data, split)
                result = cleaning_plan(data, split, raw['rules'])
            elif args.command == 'pool':
                if not args.run:
                    parser.error('--run is required')
                stage = load(args.run / 'plan.json')['stage']
                if stage not in {'cleaning', 'cleaning_merge'}:
                    parser.error('--run must contain cleaning or semantic merge results')
                result = build_pool(data, split, results(args.run, stage, data, split))
            elif args.command == 'merge-plan':
                if not args.run:
                    parser.error('--run is required')
                cleaned = results(args.run, 'cleaning', data, split)
                result = merge_plan(data, split, cleaned['rules'])
            else:
                if not args.pool:
                    parser.error('--pool is required')
                result = matrix_plan(data, split, load(args.pool))
    write_json(args.output, result)
    print({'output': str(args.output), 'jobs': result.get('task_count'), 'new_provider_calls': 0})
