"""Atomic binary criteria and evidence-only judgments; decisions are computed."""
from autorubric_protocol import aggregate

BASE_FIELDS = ('text', 'when', 'check', 'abstain')
BINARY_FIELDS = ('pass_when', 'fail_when', 'insufficient_when')
RULE_INSTRUCTION = '''每条只检查一个具体要求，统一正向表述，避免“准确且自然且深入”等多要求捆绑。
除原字段外必须包含pass_when（满足的可观察条件）、fail_when（不满足的可观察条件）、
insufficient_when（适用但证据不足的条件），均为非空字符串。
when描述适用范围，abstain描述不适用范围；不要把不适用等同于证据不足。
检查问题已经断言的事实前提与关系，允许探索正文未写出的感受；不能因答案未知就判为虚构。
作者明确指出的共有缺陷可以形成约束，不必让每条规则都复现整组偏好。
条目必须可由正文和候选输出执行，不得引用隐藏标签作为判断依据。'''

JUDGE_INSTRUCTION = '''使用task_context理解业务目标，按每条rules对左、右完整输出分别判断。
只返回{"assessments":[{"rule_index":0,"left":{...},"right":{...}}]}。
rule_index必须从0起按顺序覆盖全部规则。每侧恰好包含：
applicability: applies|not_applicable|uncertain；
verdict: pass|fail|insufficient_evidence，只有not_applicable时为null；
source_quote: 日记正文的逐字短引用或空字符串；
output_quote: 对应侧输出的逐字短引用或空字符串；reason: 简短依据。
先检查when与abstain。明确不适用时applicability=not_applicable、verdict=null。
适用性无法确认时applicability=uncertain、verdict=insufficient_evidence。
适用时按pass_when/fail_when检查；不能确定满足或不满足时使用insufficient_evidence。
一侧包含多个问题时逐个检查：任一明确违反则该侧fail；全部满足才pass；未发现明确违反但仍有判断缺口则insufficient_evidence。
pass/fail都必须有非空正文引用及对应输出引用；找不到证据不得编造引用。
不得输出分数、winner或总体胜负。程序会据两侧结果计算，双方相同允许没有区分力。
全文意思、人物和事件关系必须与引用相符；同词出现不代表同义。
必须检查问题的既定前提，而非要求问题的未知答案也已写在日记里。'''


def rule_fields(rule):
    present = set(rule).intersection(BINARY_FIELDS)
    if present and present != set(BINARY_FIELDS):
        raise ValueError('Binary rule needs pass, fail and insufficient conditions together')
    keys = BASE_FIELDS + (BINARY_FIELDS if present else ())
    if any(not isinstance(rule.get(k), str) or not rule[k].strip() for k in keys):
        raise ValueError('Rule conditions must be nonempty text')
    return {k: rule[k].strip() for k in keys}


def require_binary(rule):
    fields = rule_fields(rule)
    if not set(BINARY_FIELDS) <= set(fields):
        raise ValueError('Binary judgment requires explicit binary rule conditions')
    return fields


def validate_binary(task, value):
    rules = task['payload']['rules']
    if not rules or set(value) != {'assessments'} or not isinstance(value['assessments'], list):
        raise ValueError('Binary wire format contains only nonempty assessments')
    if len(value['assessments']) != len(rules):
        raise ValueError('Every binary rule needs exactly one assessment')
    for index, assessment in enumerate(value['assessments']):
        require_binary(rules[index])
        if (not isinstance(assessment, dict) or set(assessment) != {'rule_index', 'left', 'right'}
                or type(assessment['rule_index']) is not int or assessment['rule_index'] != index):
            raise ValueError('Invalid binary rule identity or unexpected computed fields')
        for name in ('left', 'right'):
            side = assessment[name]
            if (not isinstance(side, dict) or set(side) !=
                    {'applicability', 'verdict', 'source_quote', 'output_quote', 'reason'}):
                raise ValueError('Invalid binary side fields')
            if side['applicability'] not in ('applies', 'not_applicable', 'uncertain'):
                raise ValueError('Invalid binary applicability')
            if side['applicability'] == 'not_applicable':
                valid = side['verdict'] is None
            elif side['applicability'] == 'uncertain':
                valid = side['verdict'] == 'insufficient_evidence'
            else:
                valid = side['verdict'] in ('pass', 'fail', 'insufficient_evidence')
            if not valid:
                raise ValueError('Applicability contradicts binary verdict')
            if not all(isinstance(side[k], str) for k in ('source_quote', 'output_quote', 'reason')):
                raise ValueError('Binary evidence must be text')
            if not side['reason'].strip():
                raise ValueError('Missing binary rationale')
            if (side['source_quote'] not in task['payload']['input']['content']
                    or side['output_quote'] not in task['payload'][name]):
                raise ValueError('Binary evidence is not literal')
            if side['verdict'] in ('pass', 'fail') and (
                    not side['source_quote'].strip() or not side['output_quote'].strip()):
                raise ValueError('Determinate judgments need source and output evidence')
    return value


def binary_winner(left, right):
    if left['applicability'] == right['applicability'] == 'not_applicable':
        return 'not_applicable'
    if (left['applicability'] != 'applies' or right['applicability'] != 'applies'
            or left['verdict'] == 'insufficient_evidence' or right['verdict'] == 'insufficient_evidence'):
        return 'abstain'
    if left['verdict'] == right['verdict']:
        return 'tie'
    return 'left' if left['verdict'] == 'pass' else 'right'


def derive(task, value):
    validate_binary(task, value)
    verdicts = [binary_winner(a['left'], a['right']) for a in value['assessments']]
    return {'rule_winners': verdicts, 'winner': aggregate(verdicts),
            'method': 'binary_equal_vote_v1', 'origin': 'deterministic_code'}


def dry_binary(task):
    side = {'applicability': 'uncertain', 'verdict': 'insufficient_evidence',
            'source_quote': '', 'output_quote': '', 'reason': '离线替身，不构成质量判断'}
    return {'assessments': [{'rule_index': i, 'left': dict(side), 'right': dict(side)}
                            for i in range(len(task['payload']['rules']))]}
