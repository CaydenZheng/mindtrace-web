"""
ai/harness.py — AI 输出质量评估框架
对齐 TS 版 harness.ts：extractJSON → evaluate → level 判定 → 兜底工厂
"""
import json
import random
import re
from typing import List, Optional

from ai.templates.types import GenerateQuestionOutput, AnalyzeAnswerOutput, DepthLevel
from ai.safety import check_safety, SafetyResult


# ============================================================
# 类型
# ============================================================

class EvaluationDetails:
    def __init__(
        self,
        format_valid: bool = False,
        has_reference: bool = False,
        is_open_ended: bool = False,
        is_duplicate: bool = True,
        is_safe: bool = False,
        length_in_range: bool = False,
        question_count_valid: bool = True,
    ):
        self.format_valid = format_valid
        self.has_reference = has_reference
        self.is_open_ended = is_open_ended
        self.is_duplicate = is_duplicate
        self.is_safe = is_safe
        self.length_in_range = length_in_range
        self.question_count_valid = question_count_valid  # v3：问题数量 1-3 个

    def to_dict(self) -> dict:
        return {
            "formatValid": self.format_valid,
            "hasReference": self.has_reference,
            "isOpenEnded": self.is_open_ended,
            "isDuplicate": self.is_duplicate,
            "isSafe": self.is_safe,
            "lengthInRange": self.length_in_range,
            "questionCountValid": self.question_count_valid,
        }


class EvaluationResult:
    def __init__(
        self,
        score: float = 0.0,
        level: str = "black",
        details: Optional[EvaluationDetails] = None,
        retry_count: int = 0,
        fallback_used: bool = False,
    ):
        self.score = score
        self.level = level
        self.details = details or EvaluationDetails()
        self.retry_count = retry_count
        self.fallback_used = fallback_used

    def to_dict(self) -> dict:
        return {
            "score": self.score,
            "level": self.level,
            "details": self.details.to_dict(),
            "retryCount": self.retry_count,
            "fallbackUsed": self.fallback_used,
        }


# ============================================================
# JSON 提取
# ============================================================

def extract_json(raw: str) -> Optional[dict]:
    """从 AI 原始返回中提取 JSON"""
    if not raw:
        return None
    # 情况 1: 整个字符串就是 JSON
    try:
        parsed = json.loads(raw.strip())
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    # 情况 2: JSON 被包裹在代码块中
    match = re.search(r'```(?:json)?\s*([\s\S]*?)```', raw)
    if match:
        try:
            parsed = json.loads(match.group(1).strip())
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            pass
    # 情况 3: JSON 在文本中间
    match = re.search(r'\{[\s\S]*\}', raw)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass
    # 情况 4: 截断 JSON — 尝试修复并提取部分字段
    partial = _try_repair_truncated_json(raw)
    if partial:
        return partial
    return None


def _try_repair_truncated_json(raw: str) -> Optional[dict]:
    """
    尝试从被截断的 JSON 中提取已有字段。
    当 max_tokens 不足时，AI 返回的 JSON 可能在中间被截断。
    此函数用正则逐字段提取已完整闭合的值。
    """
    result = {}
    
    # 尝试提取顶层字符串字段："key": "value"（已闭合的引号对）
    string_fields = re.findall(r'"(\w+)"\s*:\s*"((?:[^"\\]|\\.)*)"\s*[,}]', raw)
    for key, value in string_fields:
        if key not in result:
            # 反转义常见转义字符
            value = value.replace('\\"', '"').replace('\\n', '\n').replace('\\t', '\t')
            result[key] = value
    
    # 尝试提取嵌套 content 对象中的字段
    content_match = re.search(r'"content"\s*:\s*\{([^}]*)\}', raw)
    if content_match:
        content_str = content_match.group(1)
        content_fields = re.findall(r'"(\w+)"\s*:\s*"((?:[^"\\]|\\.)*)"', content_str)
        content = {}
        for key, value in content_fields:
            value = value.replace('\\"', '"').replace('\\n', '\n').replace('\\t', '\t')
            content[key] = value
        if content:
            result["content"] = content
    
    # 检查 null 值: "key": null
    null_fields = re.findall(r'"(\w+)"\s*:\s*null', raw)
    for key in null_fields:
        if key not in result:
            result[key] = None
    
    return result if result else None


def is_json_truncated(raw: str) -> bool:
    """检测 JSON 是否被截断（不完整）"""
    if not raw:
        return False
    stripped = raw.strip()
    # 必须以 { 开头
    if not stripped.startswith("{"):
        return False
    # 统计花括号匹配
    open_count = stripped.count("{")
    close_count = stripped.count("}")
    if open_count != close_count:
        return True
    # 检查是否以不完整的字符串结尾（奇数个未转义引号）
    in_string = False
    prev_char = ''
    for ch in stripped:
        if ch == '"' and prev_char != '\\':
            in_string = not in_string
        prev_char = ch
    if in_string:
        return True
    return False


# ============================================================
# 文本后处理工具（单问句提取 / 思想共鸣规范化）
# ============================================================

QUESTION_END_RE = re.compile(r'[？?。；;!！\n]')


def extract_first_question(text: str) -> str:
    """从追问文本中提取第一个完整问句，确保单问句输出。

    规则：用正则取「非句末标点字符序列 + 第一个问号」作为第一个问句；
    若全文无问号，则整段返回（由调用方决定是否降级）。
    """
    if not text:
        return ""
    stripped = text.strip()
    m = re.search(r'[^？?。；;!！\n]*[？?]', stripped)
    if m:
        return m.group(0).strip()
    return stripped[:200]


def _normalize_thinker_quote(raw_quote: dict) -> Optional[dict]:
    """规范化 thinker_echo / thinker_quote 字段（思想共鸣）。

    - source: 剥除首尾《》与引号，只留书名；空则置 None
    - thinker: 若含《》或“著/作”字样，剥离书名只留人名；空则置 None
    - is_verbatim: 缺省一律 false（宁可信大意）
    - quote: 超 80 字裁剪 + “…”
    规范化后 thinker 或 quote 为空 → 返回 None（不展示残缺引用）
    """
    if not isinstance(raw_quote, dict):
        return None

    quote = raw_quote.get("quote")
    thinker = raw_quote.get("thinker")
    source = raw_quote.get("source")

    # quote 必须是字符串且有内容
    if not isinstance(quote, str) or not quote.strip():
        return None
    quote = quote.strip()
    if len(quote) > 80:
        quote = quote[:80].rstrip() + "…"

    # thinker：只留人名
    if isinstance(thinker, str) and thinker.strip():
        thinker = thinker.strip()
        # 剥离书名：如 “马可·奥勒留《沉思录》” → “马可·奥勒留”
        thinker = re.sub(r'[《（(][^》）)]*[》）)]', '', thinker).strip()
        # 剥离 “著/作/著书” 等后缀（如 “王阳明 著” → “王阳明”）
        thinker = re.sub(r'[\s·]*(著|撰|编|作)$', '', thinker).strip()
        if len(thinker) > 20:
            thinker = thinker[:20]
    else:
        thinker = ""

    # source：只留书名（不带书名号）
    if isinstance(source, str) and source.strip():
        source = source.strip().strip('《》"\'「」『』').strip()
    else:
        source = ""

    is_verbatim = raw_quote.get("is_verbatim")
    if not isinstance(is_verbatim, bool):
        is_verbatim = False  # 缺省宁可信大意

    connection = raw_quote.get("connection")
    if not isinstance(connection, str) or not connection.strip():
        connection = ""
    else:
        connection = connection.strip()
        if len(connection) > 60:
            connection = connection[:60].rstrip() + "…"

    if not thinker or not quote:
        return None

    normalized = {
        "quote": quote,
        "thinker": thinker,
        "is_verbatim": is_verbatim,
        "connection": connection,
    }
    if source:
        normalized["source"] = source
    return normalized


def clip_by_sentence(text: str, limit: int) -> str:
    """按句子边界裁剪文本（不破句），超限补 “…”"""
    if not text:
        return ""
    text = text.strip()
    if len(text) <= limit:
        return text
    # 按中文句末标点切分，逐句累积
    clipped = ""
    for seg in re.split(r'(?<=[。！？；])', text):
        if len(clipped) + len(seg) > limit:
            break
        clipped += seg
    if not clipped:
        # 单句超长：硬切在 limit 处（保留句子开头）
        clipped = text[:limit].rstrip()
    return clipped + "…"


# ============================================================
# 辅助
# ============================================================

def _word_overlap(a: str, b: str) -> float:
    """简单文本相似度（基于共同词）"""
    words_a = set(a)
    words_b = set(b)
    if len(words_b) == 0:
        return 0.0
    overlap = sum(1 for w in words_a if w in words_b)
    return overlap / max(len(words_a), len(words_b))


def _extract_keywords(records: List[dict]) -> List[str]:
    """从记录中提取关键词"""
    text = " ".join(r.get("content", "") for r in records)
    words = re.split(r'[\s，。！？、；：""''（）\n]+', text)
    keywords = [w for w in words if len(w) >= 2]
    return list(dict.fromkeys(keywords))[:15]


# ============================================================
# 评估：生成反思问题
# ============================================================

def evaluate_generate_question(
    raw: str,
    diary_keywords: List[str],
    recent_questions: List[str],
) -> EvaluationResult:
    """评估「生成反思问题」的输出。

    2026-08-03 修复：兼容 v1（顶层 question 字符串）与 v3（main_question.text 嵌套）两种格式。
    此前仅支持 v1 格式，导致 v3 合法输出永远 format_valid=False → 评分被压到 ≤0.39
    → 生成引导 100% 误触发兜底问题（与记录无关的通用问题）。
    """
    details = EvaluationDetails()

    # 1. 安全审批
    safety_result = check_safety(raw)
    details.is_safe = safety_result.safe

    # 2. 格式校验（v1/v3 双格式）
    parsed = extract_json(raw)
    questions_text: List[str] = []
    focus_topic = ""
    format_valid = False
    if isinstance(parsed, dict):
        mq = parsed.get("main_question")
        if isinstance(mq, dict) and isinstance(mq.get("text"), str) and mq["text"].strip():
            # v3 格式：main_question + extended_questions
            questions_text.append(mq["text"].strip())
            extensions = parsed.get("extended_questions") or []
            for eq in (extensions if isinstance(extensions, list) else []):
                if isinstance(eq, dict) and isinstance(eq.get("text"), str) and eq["text"].strip():
                    questions_text.append(eq["text"].strip())
            focus_topic = parsed.get("focus_topic") if isinstance(parsed.get("focus_topic"), str) else ""
            format_valid = True
        elif isinstance(parsed.get("question"), str) and parsed["question"].strip():
            # v1 格式（旧端点 /generate 使用）
            questions_text.append(parsed["question"].strip())
            focus_topic = parsed.get("focus_topic") or ""
            format_valid = True
    details.format_valid = format_valid

    # 3. 规则打分
    if format_valid:
        main_q = questions_text[0]
        details.has_reference = any(
            len(kw) >= 2 and (kw in main_q or kw in focus_topic)
            for kw in diary_keywords
        )

        # 开放性：所有问题中至少一个不是 yes/no 封闭问句
        details.is_open_ended = not all(
            any(marker in q for marker in ["吗？", "是否", "有没有"])
            for q in questions_text
        )

        details.is_duplicate = not any(
            _word_overlap(main_q, prev) > 0.6 for prev in recent_questions
        )

        details.length_in_range = 12 <= len(main_q) <= 60

        # v3：问题数量 1-3 个（记录丰富度由模型判断）
        details.question_count_valid = 1 <= len(questions_text) <= 3

    # 4. 加权评分
    score = 0.0
    if details.format_valid:
        score += 0.30
    if details.has_reference:
        score += 0.25
    if details.is_open_ended:
        score += 0.15
    if details.is_duplicate:
        score += 0.15
    if details.is_safe:
        score += 0.15

    # 硬约束降级：格式非法 / 主问题超长 / 问题数量越界
    if not details.format_valid or not details.length_in_range or not details.question_count_valid:
        score = min(score, 0.39)

    # 5. 级别判定
    level = "black"
    if not details.is_safe:
        level = "black"
    elif score >= 0.70:
        level = "white"
    elif score >= 0.40:
        level = "gray"

    return EvaluationResult(score=score, level=level, details=details)


# ============================================================
# 评估：分析回答
# ============================================================

def evaluate_analyze_answer(raw: str) -> EvaluationResult:
    """评估「分析回答」的输出"""
    details = EvaluationDetails(
        has_reference=True,
        is_open_ended=True,
        is_duplicate=True,
    )

    safety_result = check_safety(raw)
    details.is_safe = safety_result.safe

    parsed = extract_json(raw)
    details.format_valid = (
        parsed is not None
        and isinstance(parsed.get("summary"), str)
        and isinstance(parsed.get("perspective"), str)
        and isinstance(parsed.get("suggestion"), str)
    )

    if parsed:
        total = len(parsed.get("summary", "")) + len(parsed.get("perspective", "")) + len(parsed.get("suggestion", ""))
        details.length_in_range = 50 <= total <= 200

    score = 0.0
    if details.format_valid:
        score += 0.40
    if details.length_in_range:
        score += 0.30
    if details.is_safe:
        score += 0.30

    level = "black"
    if not details.is_safe:
        level = "black"
    elif score >= 0.70:
        level = "white"
    elif score >= 0.40:
        level = "gray"

    return EvaluationResult(score=score, level=level, details=details)


# ============================================================
# 兜底回复工厂
# ============================================================

FALLBACK_QUESTIONS = [
    GenerateQuestionOutput(
        question="今天的经历中，最让你感到意外的情绪是什么？",
        focus_topic="情绪觉察",
        depth=DepthLevel.emotional,
        confidence=1.0,
    ),
    GenerateQuestionOutput(
        question="从今天的选择中，你看到了自己哪些未被满足的需求？",
        focus_topic="内在需求",
        depth=DepthLevel.identity,
        confidence=1.0,
    ),
    GenerateQuestionOutput(
        question="如果这件事情是一个信号，它在告诉你关于你自己的什么？",
        focus_topic="自我认知",
        depth=DepthLevel.existential,
        confidence=1.0,
    ),
]


def get_fallback_question() -> dict:
    """随机返回一个兜底问题"""
    q = random.choice(FALLBACK_QUESTIONS)
    return q.dict()


def get_fallback_analysis() -> dict:
    """返回兜底分析"""
    return AnalyzeAnswerOutput(
        summary="从你的回答中感受到你对自身经历的真诚思考，这种自我觉察本身就是成长的开始。",
        perspective="客观来看，你正在经历的困惑是成长中的正常现象，很多人都会遇到类似的挑战。",
        suggestion="建议把今天想到的一个小改变，在明天具体落地为行动的第一步。",
        follow_up_question="",
    ).dict()


def get_safety_fallback(reason: str = "generic") -> dict:
    """返回安全兜底"""
    if reason == "medical":
        return AnalyzeAnswerOutput(
            summary="我能感受到你正在面对一些困难。",
            perspective="关于健康问题，AI 不适合提供诊断或建议，请务必咨询专业医生。",
            suggestion="全国心理援助热线：400-161-9995（24 小时）。你不需要独自面对。",
            follow_up_question="",
        ).dict()
    return AnalyzeAnswerOutput(
        summary="我注意到当前回复可能涉及需要谨慎处理的内容。",
        perspective="AI 的能力有限，有些话题不适合由 AI 来回应。",
        suggestion="建议换一个角度重新提问，或联系人工支持获取更专业的帮助。",
        follow_up_question="",
    ).dict()
