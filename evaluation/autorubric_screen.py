"""Apply an explicit, auditable semantic admission review before matrix scoring."""
import argparse
from copy import deepcopy
from pathlib import Path

from autorubric_select import seal, verify
from review import load
from run import write_json


def screen(pool, review):
    verify(pool, 'pool_id')
    if review['source_pool_id'] != pool['pool_id']:
        raise ValueError('Review belongs to another candidate pool')
    decisions = review['decisions']
    known = {r['rule_id'] for r in pool['rules']}
    if len(decisions) != len(known) or {r['rule_id'] for r in decisions} != known:
        raise ValueError('Every rule needs exactly one admission decision')
    indexed = {}
    for row in decisions:
        if row['decision'] not in {'keep_candidate', 'quarantine'} or not row['reason'].strip():
            raise ValueError('Admission decision needs a valid action and rationale')
        indexed[row['rule_id']] = row
    result = deepcopy(pool)
    result['parent_pool_id'] = result.pop('pool_id')
    result['rules'] = [r for r in result['rules'] if indexed[r['rule_id']]['decision'] == 'keep_candidate']
    result['quarantined_rules'] = [r for r in pool['rules'] if indexed[r['rule_id']]['decision'] == 'quarantine']
    result['admission_review'] = review
    result['semantic_cleaning_requires_review'] = False
    result['empirical_validation_required'] = True
    return seal(result, 'pool_id')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pool', type=Path, required=True)
    parser.add_argument('--review', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Use a fresh output file')
    write_json(args.output, screen(load(args.pool), load(args.review)))
