"""Local lexical recall with a small, explicit Chinese phrase dictionary.

This is candidate retrieval, not a claim of semantic equivalence. Opposing
views on the same issue may be candidates; the generator must compare them.
"""
import math
import re
import unicodedata
from collections import Counter

# Contextual phrases avoid equating server requests with interpersonal refusal,
# computer sleep with insomnia, or product reviews with workplace evaluation.
CONCEPTS = {
    "overtime": r"加班|(?:工作|忙|干活)(?:到|至)(?:深夜|很晚|凌晨)|熬夜(?:工作|赶工)|工作负荷",
    "job_search": r"求职|找工作|面试|投.{0,4}简历|投递.{0,10}(?:回复|消息|回音)",
    "evaluation": r"绩效|考核|领导.{0,8}(?:评价|肯定)|主管.{0,6}(?:反馈|看)",
    "sleep": r"失眠|睡不着|入睡|(?:夜里|凌晨).{0,5}(?:醒着|清醒)|翻来覆去",
    "commute": r"通勤|(?:地铁|公交).{0,8}(?:公司|路程)",
    "parents": r"父母|爸妈",
    "partner": r"伴侣|爱人|恋人",
    "money": r"房租|收入|开销|预算",
    "exercise": r"跑步|慢跑|晨跑|夜跑|跑了一圈",
    "study": r"备考|复习|准备考试",
    "care": r"陪诊|家人去医院|[父母]亲生病|看护|照顾.{0,5}病",
    "career": r"换工作|辞职|离职|职业选择|入职|新团队|陌生团队",
    "speaking": r"(?:会议|会上|开会|讨论).*(?:表达|发言|沉默|意见)|(?:表达|发言|沉默|意见).*(?:会议|会上|开会|讨论)",
}
WEAK = set("今天 昨天 明天 最近 之前 上次 时候 我在 我的 自己 感觉 觉得 有些 有点 一个 之后 这次 那次 真的 还是 开始 以后 然后 现在 一些 一直 因为 所以 但是 事情 问题 没有 知道 怎么 什么 这样 那样 起来 让我 我想 我也 我会 我把".split())
WEAK.add("记录")


def normalize(text):
    return unicodedata.normalize("NFKC", text or "").lower()


def concepts(text):
    text = normalize(text)
    found = {key for key, pattern in CONCEPTS.items() if re.search(pattern, text)}
    if re.search(r"休息|放假|休假|周末", text) and re.search(r"工作|同事|加班|任务", text):
        found.add("work_rest")
    if re.search(r"朋友|好友", text) and re.search(r"爽约|取消约定|赴约|失望|失落", text):
        found.add("friendship")
    if re.search(r"拒绝|说不|没说出口|不想再接", text) and re.search(r"同事|额外任务|别人的请求|帮", text):
        found.add("boundaries")
    return found


def terms(text):
    found = set()
    for chunk in re.findall(r"[\u4e00-\u9fff]+|[a-z0-9_]+", normalize(text)):
        if re.fullmatch(r"[a-z0-9_]+", chunk):
            if len(chunk) > 1:
                found.add(chunk)
        else:
            found.update(chunk[i:i + 2] for i in range(len(chunk) - 1))
    return found - WEAK


def rank_records(query, keywords, candidates, limit=8):
    """Rank complete bodies; neither cached keywords nor a profile can match alone."""
    query_terms, query_concepts = terms(query), concepts(query)
    # Repeated/generic titles are not evidence of a shared topic.
    texts = [r.content or "" for r in candidates]
    documents = [terms(text) for text in texts]
    frequency = Counter(term for document in documents for term in document)
    weight = {term: 1 + math.log((len(documents) + 1) / (count + 1)) for term, count in frequency.items()}

    def norm(document):
        return sum(weight.get(term, 1) ** 2 for term in document)

    query_norm = norm(query_terms)
    scored = []
    for record, text, document in zip(candidates, texts, documents):
        shared = query_terms & document
        overlap = sum(weight.get(term, 1) ** 2 for term in shared)
        lexical = overlap / math.sqrt(query_norm * norm(document)) if query_norm and document else 0
        shared_concepts = query_concepts & concepts(text)
        # No match on one generic word, mood or profile theme alone.
        if not shared_concepts and not (len(shared) >= 3 and lexical >= 0.18):
            continue
        supported_keywords = sum(
            1 for keyword in keywords or [] if isinstance(keyword, str) and len(keyword) >= 2
            and keyword not in WEAK and normalize(keyword) in normalize(query)
            and normalize(keyword) in normalize(text)
        )
        score = 2 * len(shared_concepts) + lexical + min(supported_keywords, 3) * 0.1
        scored.append((record, score))
    scored.sort(key=lambda pair: (-pair[1], str(getattr(pair[0], "record_date", "") or ""), str(pair[0].id)))
    return [record for record, _ in scored[:limit]]


def excerpt(text, query="", limit=240):
    """Return one exact, contiguous source span, favoring the query's topic."""
    if not text:
        return ""
    chunks = [match for match in re.finditer(r"[^。！？!?\n]+[。！？!?]?", text) if match.group().strip()]
    query_terms, query_concepts = terms(query), concepts(query)
    if not chunks:
        return text[:limit]
    # Long unpunctuated sentences need windows too; otherwise a synonym near
    # the tail can be retrieved but disappear from the model's source excerpt.
    starts = set()
    for chunk in chunks:
        starts.add(chunk.start())
        if len(chunk.group()) > limit:
            starts.update(range(chunk.start(), chunk.end() - limit + 1, max(1, limit // 2)))
            starts.add(chunk.end() - limit)
    def score(start):
        span = text[start:start + limit]
        return (4 * len(concepts(span) & query_concepts) + len(terms(span) & query_terms), -start)
    start = max(starts, key=score)
    return text[start:start + limit].strip()


def source_parts(text, budget=600):
    """Keep both ends of long inputs; the omission marker is not source text."""
    return [text] if len(text) <= budget else [text[:budget // 2], text[-budget // 2:]]
