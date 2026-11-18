"""Regressions for weighted selection and genuinely held-out group evaluation."""
from copy import deepcopy
import unittest

from autorubric_select import greedy, select, seal
from test_autorubric import fixtures


class SelectionRevisionTests(unittest.TestCase):
    def test_bootstrap_multiplicity_changes_the_selected_rule(self):
        items = [
            {'pair_id': 'p0', 'group_id': 'g0', 'label': {'preference': 'a'}},
            {'pair_id': 'p1', 'group_id': 'g1', 'label': {'preference': 'a'}},
        ]
        matrix = {('p0', 'first'): 'a', ('p1', 'first'): 'b',
                  ('p0', 'second'): 'b', ('p1', 'second'): 'a'}
        first = greedy(items, ['first', 'second'], matrix, weights={'g0': 3, 'g1': 1})
        second = greedy(items, ['first', 'second'], matrix, weights={'g0': 1, 'g1': 3})
        self.assertEqual(first['selected'], ['first'])
        self.assertEqual(second['selected'], ['second'])

    def test_holdout_labels_cannot_change_that_folds_rule_selection(self):
        data, split, _, pool, matrix = fixtures()
        result = select(data, split, pool, matrix, repetitions=20)
        self.assertIn('cross_validation', result)
        fold = result['cross_validation']['folds'][0]
        modified = deepcopy(data)
        for item in modified['items']:
            if item['group_id'] in fold['validation_groups']:
                item['label']['preference'] = 'b' if item['label']['preference'] == 'a' else 'a'
        # Update only version bindings. The cached judgments remain identical.
        modified.pop('dataset_id')
        modified = seal(modified, 'dataset_id')
        modified_split = {**split, 'dataset_id': modified['dataset_id']}
        modified_split.pop('split_id')
        modified_split = seal(modified_split, 'split_id')
        modified_pool = {**pool, 'dataset_id': modified['dataset_id'], 'split_id': modified_split['split_id']}
        modified_pool.pop('pool_id')
        modified_pool = seal(modified_pool, 'pool_id')
        modified_matrix = {**matrix, 'dataset_id': modified['dataset_id'],
                           'split_id': modified_split['split_id'], 'pool_id': modified_pool['pool_id']}
        modified_matrix.pop('matrix_id')
        modified_matrix = seal(modified_matrix, 'matrix_id')
        changed = select(modified, modified_split, modified_pool, modified_matrix, repetitions=20)
        changed_fold = changed['cross_validation']['folds'][0]
        self.assertEqual(fold['selected'], changed_fold['selected'])
        self.assertEqual(fold['frequency'], changed_fold['frequency'])
        self.assertEqual(fold['training_groups'], changed_fold['training_groups'])
        self.assertFalse(set(fold['training_groups']) & set(fold['validation_groups']))


if __name__ == '__main__':
    unittest.main()
