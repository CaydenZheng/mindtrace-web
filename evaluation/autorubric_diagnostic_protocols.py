"""Versioned diagnostic candidates; legacy protocols and raw evidence stay intact."""
from copy import deepcopy

from autorubric_binary import (JUDGE_INSTRUCTION, derive, dry_binary, validate_binary)

PAIRWISE_INSTRUCTION = '''使用task_context理解目标，仅按给定的一条规则比较两侧完整输出。
先分别确定规则适用性，再比较违反程度。preferred_output始终表示更符合规则、违反更轻的一侧，绝不表示违反更严重的一侧。
不得因该规则不适用而改用通用质量、其他规则或作者偏好选胜者。
恰好返回以下JSON字段：
{"left_applicability":"applies|not_applicable|uncertain",
"right_applicability":"applies|not_applicable|uncertain",
"preferred_output":"left|right|tie|not_applicable|abstain",
"reason":"说明哪侧更符合本条规则及原因",
"source_quote":"正文逐字短引用或空串",
"left_quote":"左输出逐字短引用或空串","right_quote":"右输出逐字短引用或空串"}。
双方均applies才可返回left/right/tie；违反程度相同才是tie。
双方均not_applicable必须返回not_applicable，不能用tie代替。
其余适用性组合必须abstain；双方适用但证据不足也可abstain。
选left表示左侧违反更轻，选right表示右侧违反更轻。理由必须与该方向一致。
left/right/tie必须提供非空正文及两侧输出逐字引用。引用存在只代表可核查，不代表理解必然正确。'''

PREMISE_INSTRUCTION = JUDGE_INSTRUCTION.replace('每侧恰好包含：', '每侧基础字段包含：') + '''
本版本在每侧原有五个字段之外增加premise_checks数组，不增加winner。
先逐个检查主问题和延伸问题中与本条规则相关的事实前提，再给该侧verdict。
区分“问题在问什么”与“问题已经当真了什么”：问号、引用开头、询问细节都不会自动消除既定前提。
核对人物、动作、时间、地点、事件关系以及已归给作者的评价；正文只是提及某事件，不自动证明作者在该事件内做过某动作。
允许开放探索正文没写的感受或明确可否认的假设，不能把未知答案本身算成错误事实。
每个检查项恰好包含：claim（简短前提/探索内容）、kind（asserted_fact|open_exploration）、
support（supported|unsupported|uncertain|not_required）、source_quote、output_quote。
引用必须来自正文/对应侧，output_quote非空；supported必须有非空正文引用。
asserted_fact的support只能为supported/unsupported/uncertain；open_exploration必须为not_required。
unsupported表示问题把正文未支持的事实当真；uncertain表示是否构成该前提或正文是否支持仍无法确定。
仅记录与当前规则有关的前提；任一asserted_fact为unsupported则该侧fail，存在uncertain时不能pass。
规则适用时每侧至少记录一项，至多12项；没有事实预设时记录相关的open_exploration。
明确不适用或适用性未知时数组为空。理由简短，不复述整段日记，不遗漏两侧共有缺陷。'''


def validate_pairwise(task, value):
    fields = {'left_applicability', 'right_applicability', 'preferred_output',
              'reason', 'source_quote', 'left_quote', 'right_quote'}
    if len(task['payload']['rules']) != 1 or set(value) != fields:
        raise ValueError('Pairwise v2 requires one rule and exact fields')
    if not all(isinstance(v, str) for v in value.values()) or not value['reason'].strip():
        raise ValueError('Pairwise v2 requires text evidence and rationale')
    statuses = (value['left_applicability'], value['right_applicability'])
    if any(s not in {'applies', 'not_applicable', 'uncertain'} for s in statuses):
        raise ValueError('Invalid pairwise applicability')
    preferred = value['preferred_output']
    allowed = ({'not_applicable'} if statuses == ('not_applicable', 'not_applicable')
               else {'left', 'right', 'tie', 'abstain'} if statuses == ('applies', 'applies')
               else {'abstain'})
    if preferred not in allowed:
        raise ValueError('Preferred output contradicts applicability')
    for field, text in [('source_quote', task['payload']['input']['content']),
                        ('left_quote', task['payload']['left']), ('right_quote', task['payload']['right'])]:
        if value[field] not in text or (preferred in {'left', 'right', 'tie'} and not value[field].strip()):
            raise ValueError('Pairwise evidence must be literal and nonempty for determinate comparisons')
    return value


def dry_pairwise(task):
    return {'left_applicability': 'uncertain', 'right_applicability': 'uncertain',
            'preferred_output': 'abstain', 'reason': '离线替身，不构成质量判断',
            'source_quote': '', 'left_quote': '', 'right_quote': ''}


def validate_premise(task, value):
    # Validate the base schema before using any nested content. Do not mutate raw evidence.
    base = deepcopy(value)
    if not isinstance(base.get('assessments'), list):
        raise ValueError('Missing premise assessments')
    for row in base['assessments']:
        if not isinstance(row, dict):
            raise ValueError('Invalid premise assessment')
        for name in ('left', 'right'):
            if not isinstance(row.get(name), dict) or 'premise_checks' not in row[name]:
                raise ValueError('Missing premise checks')
            row[name].pop('premise_checks')
    validate_binary(task, base)
    for row in value['assessments']:
        for name in ('left', 'right'):
            side = row[name]
            checks = side['premise_checks']
            if not isinstance(checks, list) or len(checks) > 12:
                raise ValueError('Invalid premise checks array')
            if (side['applicability'] == 'applies') != bool(checks):
                raise ValueError('Applicable rules need checks; other states need an empty list')
            for check in checks:
                if (not isinstance(check, dict) or set(check) !=
                        {'claim', 'kind', 'support', 'source_quote', 'output_quote'}
                        or not all(isinstance(v, str) for v in check.values())
                        or not check['claim'].strip() or not check['output_quote'].strip()):
                    raise ValueError('Invalid premise check fields')
                allowed = {'supported', 'unsupported', 'uncertain'} if check['kind'] == 'asserted_fact' else (
                    {'not_required'} if check['kind'] == 'open_exploration' else set())
                if check['support'] not in allowed:
                    raise ValueError('Premise kind contradicts support')
                if (check['source_quote'] not in task['payload']['input']['content']
                        or check['output_quote'] not in task['payload'][name]
                        or (check['support'] == 'supported' and not check['source_quote'].strip())):
                    raise ValueError('Premise evidence is missing or not literal')
            supports = {check['support'] for check in checks}
            if 'unsupported' in supports and side['verdict'] != 'fail':
                raise ValueError('Unsupported relevant fact requires fail')
            if 'uncertain' in supports and side['verdict'] == 'pass':
                raise ValueError('Uncertain relevant premise cannot pass')
    return value


def derive_premise(task, value):
    validate_premise(task, value)
    base = deepcopy(value)
    for row in base['assessments']:
        for name in ('left', 'right'):
            row[name].pop('premise_checks')
    result = derive(task, base)
    result['method'] = 'binary_premise_equal_vote_v1'
    return result


def dry_premise(task):
    value = dry_binary(task)
    for row in value['assessments']:
        for name in ('left', 'right'):
            row[name]['premise_checks'] = []
    return value
