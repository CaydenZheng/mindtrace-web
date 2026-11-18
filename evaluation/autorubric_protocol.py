"""Versioned task context and evidence schema for diary-question rubric judging."""
from collections import Counter


TASK_CONTEXT = {
    'version': 'mindtrace-reflection-1.0',
    'business_template': 'generate_question/3.2',
    'goal': '根据日记具体内容提出自然、值得作者回答、能帮助作者看清经历和想法的反思问题。',
    'role': '以提问帮助作者自我观察，尊重作者选择；避免评判、说教、诊断及布置改进任务。',
    'styles': '允许探询具体细节、连接经历、温和检验假设、转换视角。不同风格按语境判断。',
    'constraints': [
        '准确理解正文已表达的事实、持续状态、情绪对象与因果；承接已知信息再探索未展开部分。',
        '表达口语化、一遍可懂；比喻需要明确落点。提问中的假设应可由作者否认，避免当成既定事实。',
        '整组输出由主问题与围绕同一主题的延伸问题组成，主问题是核心。单问题任务只比较该问题。',
        '问题数量随记录信息量变化。数量更多、文字更长、抽象程度更高本身不增加质量。',
        '整组标签只表示整体相对偏好，无法据此推断每个子问题的胜负或绝对合格。',
        '作者偏好是开发目标。评委仅使用提供的正文与输出，未知的个人经历与意图保持未知。',
    ],
}

JUDGE_INSTRUCTION = '''使用task_context理解业务目标，严格按rules逐条检查两侧完整输出。
先检查适用条件及abstain条件，再记录左侧和右侧各自的事实与违反情况，最后比较。
引用只能来自本次input.content及对应侧输出。应给可核查的简短依据。
先完成两侧评估，再给胜负。适用性不同或材料不足时保留不确定性，避免扩大规则适用范围。
每条assessment包含rule_index（从0开始）、left、right、winner和reason。
每侧包含applicability（applies|not_applicable|uncertain）、violation、source_quote、output_quote、reason。
violation在适用时为整数：0满足要求，1轻微违反，2明确违反，3严重违反；不适用或不确定时为null。
适用时两侧都必须给出正文与对应输出的非空逐字引用。
两侧都适用时，违反程度较低的一侧胜出，程度相同为tie。
两侧都不适用时为not_applicable，其余不能比较的情况为abstain。
多规则等权计票：left票多则left，right票多则right；票数相同且有明确方向票则tie；
没有方向票时，如有abstain则abstain，否则如有tie则tie，其余为not_applicable。
返回JSON：{"assessments":[...],"winner":"left|right|tie|not_applicable|abstain","reason":"简短比较依据"}。'''

MINING_INSTRUCTION = '''根据已知作者偏好及解释提出可验证的规则假设。
direction为good时归纳偏好输出的优点，为bad时从次选输出的缺陷归纳正向要求。
round仅用于互补采样。每次最多5条，材料不足时允许0条。
规则应包含适用条件、可观察的检查方法和不适用条件。
作者只给整组偏好时，应把原因作为待验证假设；作者明确指出两侧共有缺陷时可以归纳约束。
遵守task_context的业务目标，避免固化具体问法、依赖隐藏标签、依据问题数量或特定词面代替语义判断。
source_pair_ids只能引用本次pair_id。'''


def aggregate(verdicts):
    votes = Counter(verdicts)
    if votes['left'] != votes['right']:
        return 'left' if votes['left'] > votes['right'] else 'right'
    if votes['left']:
        return 'tie'
    if votes['abstain']:
        return 'abstain'
    if votes['tie']:
        return 'tie'
    return 'not_applicable'


def side_winner(left, right):
    if left['applicability'] == right['applicability'] == 'not_applicable':
        return 'not_applicable'
    if left['applicability'] != 'applies' or right['applicability'] != 'applies':
        return 'abstain'
    if left['violation'] == right['violation']:
        return 'tie'
    return 'left' if left['violation'] < right['violation'] else 'right'


def validate_judgment(task, value):
    if not task['payload']['rules']:
        raise ValueError('Structured judgment requires at least one rule')
    if set(value) != {'assessments', 'winner', 'reason'} or not isinstance(value['assessments'], list):
        raise ValueError('Invalid structured judgment fields')
    if not isinstance(value['reason'], str) or not value['reason'].strip():
        raise ValueError('Missing comparison rationale')
    assessments = value['assessments']
    if len(assessments) != len(task['payload']['rules']):
        raise ValueError('Every rule needs one assessment')
    for index, assessment in enumerate(assessments):
        if (not isinstance(assessment, dict)
                or set(assessment) != {'rule_index', 'left', 'right', 'winner', 'reason'}
                or type(assessment['rule_index']) is not int or assessment['rule_index'] != index):
            raise ValueError('Rule assessment identity mismatch')
        if not isinstance(assessment['reason'], str) or not assessment['reason'].strip():
            raise ValueError('Missing rule comparison rationale')
        for side_name in ('left', 'right'):
            side = assessment[side_name]
            if (not isinstance(side, dict)
                    or set(side) != {'applicability', 'violation', 'source_quote', 'output_quote', 'reason'}):
                raise ValueError('Invalid side assessment')
            if side['applicability'] not in ('applies', 'not_applicable', 'uncertain'):
                raise ValueError('Invalid applicability')
            if not all(isinstance(side[key], str) for key in ('source_quote', 'output_quote', 'reason')):
                raise ValueError('Evidence must be text')
            if not side['reason'].strip():
                raise ValueError('Missing side rationale')
            if (side['source_quote'] not in task['payload']['input']['content']
                    or side['output_quote'] not in task['payload'][side_name]):
                raise ValueError('Evidence quote is not literal')
            if side['applicability'] == 'applies':
                if type(side['violation']) is not int or side['violation'] not in range(4):
                    raise ValueError('Applicable rule needs an integer violation level from 0 to 3')
                if not side['source_quote'].strip() or not side['output_quote'].strip():
                    raise ValueError('Applicable rule needs source and output evidence')
            elif side['violation'] is not None:
                raise ValueError('Inapplicable or uncertain rules must not receive violation scores')
        if assessment['winner'] != side_winner(assessment['left'], assessment['right']):
            raise ValueError('Rule winner contradicts side assessments')
    if value['winner'] != aggregate([row['winner'] for row in assessments]):
        raise ValueError('Overall winner contradicts rule assessments')
    return value


def dry_judgment(task):
    side = {'applicability': 'uncertain', 'violation': None, 'source_quote': '',
            'output_quote': '', 'reason': '离线替身，无质量判断'}
    return {'assessments': [{'rule_index': index, 'left': dict(side), 'right': dict(side),
                            'winner': 'abstain', 'reason': '离线替身'}
                           for index in range(len(task['payload']['rules']))],
            'winner': 'abstain', 'reason': '离线替身，无质量判断'}
