"""Source checks and explicit overclaim rules, not a semantic truth detector."""
import re

QUOTES = re.compile(r'“([^”\n]+)”|「([^」\n]+)」|『([^』\n]+)』|"([^"\n]+)"')
OVERCLAIM = re.compile(
    r"你(?:总是|从来|永远|注定|天生)|本质上|骨子里|始终|"
    r"(?:说明|证明|意味着)你(?:是|有|在|缺乏|需要)|"
    r"(?:回避型|焦虑型|讨好型|自恋型)(?:人格|依恋)?|"
    r"潜意识|原生家庭|人格障碍|抑郁症|躁郁症|创伤反应|"
    r"你(?:只是|其实是).{0,12}(?:逃避|害怕|缺乏)|"
    r"(?:你应该|建议你|你必须|你需要学会|你要做的是|不妨尝试)"
)


def reflection_issues(value, sources):
    """Check quoted spans against individual inputs; never join unrelated sources.

    A pass only means these explicit rules passed. It does not prove that a
    paraphrase is entailed or that the reflection will be useful to the user.
    """
    issues = set()
    if isinstance(value, dict):
        for key, child in value.items():
            if key not in {"thinker_echo", "thinker_quote", "history_snippets"}:
                issues.update(reflection_issues(child, sources))
    elif isinstance(value, list):
        for child in value:
            issues.update(reflection_issues(child, sources))
    elif isinstance(value, str):
        def remove_verified_quote(match):
            quoted = next(part for part in match.groups() if part is not None)
            if not any(quoted in source for source in sources):
                issues.add("unsupported_quote")
                return match.group()
            return ""
        unquoted = QUOTES.sub(remove_verified_quote, value)
        if OVERCLAIM.search(unquoted):
            issues.add("overclaim_or_advice")
    return sorted(issues)


def without_unverified_thinker(summary):
    """There is no verified quote catalog. Also suppress legacy stored quotes."""
    if not isinstance(summary, dict):
        return summary
    return {**summary, "thinker_echo": None}
