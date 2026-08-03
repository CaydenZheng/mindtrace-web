"""
ai/fallbacks.py — 预设高质量反思问题库
当 AI 不可用或生成质量不达标时作为兜底方案
"""

FALLBACK_QUESTIONS = [
    {
        "question": "你记录下的这件事，如果从一个旁观者的视角来看，会有什么不同的发现？",
        "style": "perspective",
    },
    {
        "question": "在这段经历中，有没有一个瞬间让你感到意外——无论是惊喜还是困惑？",
        "style": "explore",
    },
    {
        "question": "这种感觉或者说想法，在你生活的其他方面是否也出现过？",
        "style": "connect",
    },
    {
        "question": "如果情况和你所以为的完全相反，那可能会是什么样子？",
        "style": "challenge",
    },
    {
        "question": "这段记录中，你觉得最重要的是什么？为什么是它？",
        "style": "explore",
    },
    {
        "question": "如果明天再回头看今天写下的这段文字，你会最想记住什么？",
        "style": "perspective",
    },
    {
        "question": "你说的这件事，和你一直以来对自己的认识之间，有没有什么微妙的出入？",
        "style": "connect",
    },
    {
        "question": "在你的叙述中，有没有哪个词是你不经意间用了，但其实承载了很多情绪的？",
        "style": "explore",
    },
    {
        "question": "如果你可以对这件事中的自己说一句话，你会说什么？",
        "style": "perspective",
    },
    {
        "question": "这段经历让你对自己有了什么新的认识——哪怕是很小的一点？",
        "style": "explore",
    },
    {
        "question": "在你的描述中，最让你感到矛盾的是什么？这种矛盾可能来自哪里？",
        "style": "challenge",
    },
    {
        "question": "如果这件事是一部小说中的一个章节，你希望它接下来的走向是什么？",
        "style": "perspective",
    },
]
