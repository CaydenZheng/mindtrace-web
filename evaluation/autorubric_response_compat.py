"""Opt-in compatibility for non-decision notes; preserve every raw field."""
from copy import deepcopy

from autorubric_diagnostic_protocols import derive_premise, validate_premise


def core_and_notes(value):
    core = deepcopy(value)
    notes = []
    if not isinstance(core, dict) or not isinstance(core.get('assessments'), list):
        raise ValueError('Missing premise assessments')
    for i, row in enumerate(core['assessments']):
        if not isinstance(row, dict):
            raise ValueError('Invalid assessment')
        for side in ('left', 'right'):
            current = row.get(side)
            if not isinstance(current, dict) or not isinstance(current.get('premise_checks'), list):
                raise ValueError('Missing premise checks')
            for j, check in enumerate(current['premise_checks']):
                if not isinstance(check, dict):
                    raise ValueError('Invalid premise check')
                if 'reason' in check:
                    reason = check.pop('reason')
                    if not isinstance(reason, str):
                        raise ValueError('Optional check reason must be text')
                    notes.append({'path': f'assessments[{i}].{side}.premise_checks[{j}].reason',
                                  'value': reason, 'action': 'retained_in_raw_not_used_for_decision'})
    return core, notes


def validate_with_notes(task, value):
    core, _ = core_and_notes(value)
    validate_premise(task, core)
    return value  # Keep original notes; never rewrite verdicts or quotes.


def derive_with_notes(task, value):
    core, notes = core_and_notes(value)
    result = derive_premise(task, core)
    result['method'] = 'binary_premise_optional_notes_v2'
    result['compatibility_notes'] = notes
    return result
