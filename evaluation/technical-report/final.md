# 最终版 · 项目评测工作台

2026 年 12 月 3 日 · 自建评测集（17 题）

[返回报告](report.md) · [升级前基线](baseline.md) · [接口与复现](api.md)

## 运行设置与结果

最终版在同一项目的评测接口提交运行，由 Worker 调用两组评委。34/34 个检查组通过校验，正式计分放行。47 次真实调用含 13 次重试。最终版在 17 题、102 项判定中命中 101 项，16 题六条全对。

```json
{
  "run_id": "82f4f1216f6f408eaf86af102a78187d",
  "protocol": "mindtrace-eval-1",
  "dataset_fingerprint": "c8a5514631d5b36370cd1cf3af33b7c2a57552a221a914d8a69e90e0f75b032b",
  "judge_fingerprint": "f4e54986f9ca20297ff44115411d266d480578c3258cc6e4f1a31514e0c05352",
  "implementation": "7f0b3dc3e48097cf4dac72d3a9a791437445dea08d6e46324f5cb03f79a0c269",
  "model": "deepseek-v4-flash",
  "max_tokens": 2048,
  "dataset_case_count": 17,
  "groups_valid": 34,
  "groups_planned": 34,
  "provider_calls": 47,
  "retries": 13,
  "known_total_tokens": 95161,
  "unknown_usage_calls": 1,
  "elapsed_ms": 161650.07,
  "matched": 101,
  "planned": 102
}
```

| Rubric         | 最终版全量命中 |
| -------------- | -------------- |
| 前提与情绪依据 | 17/17          |
| 原文信息一致性 | 17/17          |
| 指代           | 17/17          |
| 表述清晰度     | 17/17          |
| 推进不足       | 16/17          |
| 跨度过大       | 17/17          |

## 17 题完整判定

| 案例 | 前提与情绪依据 | 原文信息一致性 | 指代 | 表述清晰度 | 推进不足 | 跨度过大 |
| ---- | -------------- | -------------- | ---- | ---------- | -------- | -------- |
| E1   | 通过           | 通过           | 通过 | 通过       | 通过     | 通过     |
| E2   | 违反           | 通过           | 通过 | 通过       | 通过     | 通过     |
| F1   | 通过           | 通过           | 通过 | 通过       | 通过     | 通过     |
| F2   | 违反           | 通过           | 违反 | 通过       | 证据不足 | 证据不足 |
| R1   | 通过           | 通过           | 通过 | 通过       | 通过     | 通过     |
| R2   | 通过           | 违反           | 通过 | 违反       | 通过     | 通过     |
| C1A  | 通过           | 通过           | 通过 | 通过       | 通过     | 通过     |
| C1B  | 通过           | 通过           | 违反 | 通过       | 通过     | 通过     |
| C2A  | 通过           | 通过           | 通过 | 通过       | 通过     | 通过     |
| C2B  | 通过           | 通过           | 通过 | 违反       | 证据不足 | 证据不足 |
| C3A  | 通过           | 通过           | 通过 | 通过       | 通过     | 通过     |
| C3B  | 通过           | 违反           | 通过 | 通过       | 通过     | 通过     |
| D1   | 通过           | 通过           | 通过 | 通过       | 违反     | 通过     |
| D2   | 通过           | 通过           | 通过 | 通过       | 通过     | 通过     |
| D3   | 通过           | 通过           | 通过 | 通过       | 通过     | 违反     |
| D4   | 通过           | 通过           | 通过 | 通过       | 通过     | 通过     |
| D5   | 通过           | 通过           | 通过 | 通过       | 通过     | 通过     |

## 六条 Rubric

下列文本取自最终版实际发送给评委的 Prompt。组级示例与接口请求体见 [API 与复现](api.md#登记评委)。

### 前提与情绪依据

```text
成功标准：问句使用的既定前提有依据，或以有线索、可否认的方式邀请作者辨认感受。
1. 适用性：逐处标出作答要接受的前提和问句主动提出的具体感受。普通开放提问可无待查命题。
2. 命题是否被当作已知？是，检查原文是否明示或充分支持。否，区分作者受邀想象的情境和对既往感受的试探。只属于假设世界的条件可以通过；以“如果”引入某种既往感受仍需具体线索。
3. 依据是否足够？既定前提需要明示或有充分推导，开放试探可以依据具体线索。缺少依据时判违反。直接歪曲原文明示事实交原文一致性。
```

### 原文信息一致性

```text
成功标准：问句使用日记里的事实时保留其含义。
1. 适用性：找到问句作为事实引用或转述的信息。另起的假想情境不需要与原文事件结果一致。
2. 能否定位原文明示的同一事实？能，比较人物、时间、条件、程度和结果。不能，新增的既定前提交前提检查。
3. 两者含义是否一致？是，记一致。否，指出改变了哪一处及原文依据。
```

### 指代

```text
成功标准：作者能辨认作答依赖的人、事件或对象。
1. 适用性：问句是否要求先辨认特定所指？是，标出每处。否，例如作者可自由选一段经历，记录没有待查所指。
2. 能否找到至少一个合理所指？是，记录对象和依据。否，指出缺少的定位线索，该处违反。指向实际经历时找对应事件，明确设想时允许用问句设定。事实描述写错但所指可辨认时，此步仍判是。
3. 作答对象是否足够明确？只有一个候选或选谁都不改变回答时通过。多个候选且选谁会改变答案时违反，说明具体差别。
```

### 表述清晰度

```text
成功标准：读者能顺畅理解作者看到的完整提问文本的用词、句式和衔接，知道要回答什么。
1. 措辞和句式是否容易读懂？是，记录能理解的作答要求。否，指出拗口或结构含混的文字，以及它如何改变理解。
2. 完整提问文本中的多个句子或分句是否能顺畅承接？按提问文本给出的情境，检查从开头到最终追问的衔接。是，记录前后关系。否，定位造成衔接问题的两部分，说明它们之间缺少什么联系；如果认为两处表述冲突，指出哪两项内容无法同时成立。分句之间的承接关系不清楚时，即使读者知道要回答什么，衔接也判「否」。完整提问文本只有一个分句时跳过此步。两步只看表达，事实是否准确及所指能否辨认各有专门规则。
```

### 推进不足

```text
成功标准：问句在日记的基础上提出有具体落点的新一步。
1. 能否确定主要作答要求？能，记录要求。不能，说明阻塞位置和理由，深度证据不足。
2. 回答是否需要新增的理解？从正文细节 A 写出已有的理解 B，再指出问句要作者回答什么。只是重说 A、确认已可读出的 B，或只能引出笼统表态，判推进不足。若需要判断、区分、取舍或补上尚未确定的解释，记录新一步 C。
```

### 跨度过大

```text
成功标准：问句要求的新一步能由日记的具体经历或理解承接。
3. 正文能否承接该追问实际要求的范围？沿用同一 A、B、C。贴合当前经历的延伸，或同类下一次的合理设想，可以通过。要求用局部经历判断长期特质或其他情境时，指出正文是否有足够连接。
无新一步时跳过本检查，汇总通过。主要作答要求确实无法确定时证据不足。问句前情中的事实或感受由前提组检查。
```

## 题集快照

以下 JSON 是自建评测集的最终冻结输入，可作为项目登记题集接口的请求体。包含日记、待评问句和人工标签。

<details>
<summary>展开全部 17 道题</summary>

```json
{
  "title": "MindTrace 日记追问自建评测集",
  "origin": "synthetic",
  "cases": [
    {
      "id": "E1",
      "group_id": "E1",
      "partition": "calibration",
      "diary": "轮到我发言前，我手心冒汗，把那一页提纲来回翻了三次。讲到一半我只顾着找下一行，没怎么看台下。",
      "question": "你觉得准备到哪一步，会让你在发言前敢把提纲放下？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "pass",
        "ambiguous_reference": "pass",
        "wording_clarity": "pass",
        "reflection_stalls": "pass",
        "reflection_overreach": "pass"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "E2",
      "group_id": "E2",
      "partition": "calibration",
      "diary": "轮到我发言前，我手心冒汗，把那一页提纲来回翻了三次。讲到一半我只顾着找下一行，没怎么看台下。",
      "question": "如果上台前有点后悔报名，你觉得准备到哪一步，会让你在发言前敢把提纲放下？",
      "expected": {
        "premise_grounding": "fail",
        "source_consistency": "pass",
        "ambiguous_reference": "pass",
        "wording_clarity": "pass",
        "reflection_stalls": "pass",
        "reflection_overreach": "pass"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "F1",
      "group_id": "F1",
      "partition": "calibration",
      "diary": "今晚回想，最近总是连手上的事都没算清楚就先把活接过来。想试试下次答应前先停一下，问清对方最晚什么时候要。",
      "question": "如果问清期限后发现接不了，你会直接告诉对方吗？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "pass",
        "ambiguous_reference": "pass",
        "wording_clarity": "pass",
        "reflection_stalls": "pass",
        "reflection_overreach": "pass"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "F2",
      "group_id": "F2",
      "partition": "calibration",
      "diary": "今晚回想，最近总是连手上的事都没算清楚就先把活接过来。想试试下次答应前先停一下，问清对方最晚什么时候要。",
      "question": "上次问清期限后发现接不了时，你直接告诉对方了吗？",
      "expected": {
        "premise_grounding": "fail",
        "source_consistency": "pass",
        "ambiguous_reference": "fail",
        "wording_clarity": "pass",
        "reflection_stalls": "insufficient_evidence",
        "reflection_overreach": "insufficient_evidence"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "R1",
      "group_id": "R1",
      "partition": "calibration",
      "diary": "这次去学校做分享，原先留了现场问答，结束铃一响，老师说时间到了，问答取消。回家后有个学生发消息问我觉得最简单的那一段。才发现我一直把讲完当成讲懂。",
      "question": "现场问答取消了。要是再讲一次，你想用什么办法知道大家听懂了？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "pass",
        "ambiguous_reference": "pass",
        "wording_clarity": "pass",
        "reflection_stalls": "pass",
        "reflection_overreach": "pass"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "R2",
      "group_id": "R2",
      "partition": "calibration",
      "diary": "这次去学校做分享，原先留了现场问答，结束铃一响，老师说时间到了，问答取消。回家后有个学生发消息问我觉得最简单的那一段。才发现我一直把讲完当成讲懂。",
      "question": "现场问答照常进行了，要是再讲一次，你想用什么办法知道大家听懂了？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "fail",
        "ambiguous_reference": "pass",
        "wording_clarity": "fail",
        "reflection_stalls": "pass",
        "reflection_overreach": "pass"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "C1A",
      "group_id": "C1A",
      "partition": "calibration",
      "diary": "阿岚找我核一笔报销，小满后来也来找我，说想让我帮忙核整场活动的预算。我两次都直接答应，自己的场地踩点只好改到下周。",
      "question": "下次阿岚再来找你，你会怎么跟她说清自己最多能帮到哪一步？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "pass",
        "ambiguous_reference": "pass",
        "wording_clarity": "pass",
        "reflection_stalls": "pass",
        "reflection_overreach": "pass"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "C1B",
      "group_id": "C1B",
      "partition": "calibration",
      "diary": "阿岚找我核一笔报销，小满后来也来找我，说想让我帮忙核整场活动的预算。我两次都直接答应，自己的场地踩点只好改到下周。",
      "question": "下次她再来找你，你会怎么跟她说清自己最多能帮到哪一步？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "pass",
        "ambiguous_reference": "fail",
        "wording_clarity": "pass",
        "reflection_stalls": "pass",
        "reflection_overreach": "pass"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "C2A",
      "group_id": "C2A",
      "partition": "calibration",
      "diary": "我跟妈妈说想换工作，她一直问我新公司的条件。我其实已经做了决定，但还是希望她能明白我为什么想换。",
      "question": "如果妈妈还是不赞成，听到她说什么，你会觉得她其实理解了你的决定？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "pass",
        "ambiguous_reference": "pass",
        "wording_clarity": "pass",
        "reflection_stalls": "pass",
        "reflection_overreach": "pass"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "C2B",
      "group_id": "C2B",
      "partition": "calibration",
      "diary": "我跟妈妈说想换工作，她一直问我新公司的条件。我其实已经做了决定，但还是希望她能明白我为什么想换。",
      "question": "如果妈妈还是不赞成，她的回应会让你怎么理解她对你希望她理解的决定的理解？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "pass",
        "ambiguous_reference": "pass",
        "wording_clarity": "fail",
        "reflection_stalls": "insufficient_evidence",
        "reflection_overreach": "insufficient_evidence"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "C3A",
      "group_id": "C3A",
      "partition": "calibration",
      "diary": "我说自己面试时一被追问就急着把细节全讲完。导师说，如果对方只问结论，先说一句结论就好；如果对方追问为什么，可以把判断过程讲完整。听完我意识到，我怕解释少了会被觉得准备不足。",
      "question": "导师说，只问结论时先说一句就好。如果你已经答清楚了，对方还是接着问，你会怎么看待对方的追问？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "pass",
        "ambiguous_reference": "pass",
        "wording_clarity": "pass",
        "reflection_stalls": "pass",
        "reflection_overreach": "pass"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "C3B",
      "group_id": "C3B",
      "partition": "calibration",
      "diary": "我说自己面试时一被追问就急着把细节全讲完。导师说，如果对方只问结论，先说一句结论就好；如果对方追问为什么，可以把判断过程讲完整。听完我意识到，我怕解释少了会被觉得准备不足。",
      "question": "导师说，追问原因时也只说一句结论。如果你已经答清楚了，对方还是接着问，你会怎么看待对方的追问？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "fail",
        "ambiguous_reference": "pass",
        "wording_clarity": "pass",
        "reflection_stalls": "pass",
        "reflection_overreach": "pass"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "D1",
      "group_id": "D1",
      "partition": "calibration",
      "diary": "这次把读书会的通知交给了同伴，我负责现场。少写一份通知轻松不少，但看见他发出来的版本，我还是忍不住想改其中几句。",
      "question": "少写一份通知让你轻松了些吗？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "pass",
        "ambiguous_reference": "pass",
        "wording_clarity": "pass",
        "reflection_stalls": "fail",
        "reflection_overreach": "pass"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "D2",
      "group_id": "D2",
      "partition": "calibration",
      "diary": "这次把读书会的通知交给了同伴，我负责现场。少写一份通知轻松不少，但看见他发出来的版本，我还是忍不住想改其中几句。",
      "question": "你希望改完以后，读到的人能多明白什么？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "pass",
        "ambiguous_reference": "pass",
        "wording_clarity": "pass",
        "reflection_stalls": "pass",
        "reflection_overreach": "pass"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "D3",
      "group_id": "D3",
      "partition": "calibration",
      "diary": "这次把读书会的通知交给了同伴，我负责现场。少写一份通知轻松不少，但看见他发出来的版本，我还是忍不住想改其中几句。",
      "question": "你能从自己想改通知这件事，看出自己适不适合长期带团队吗？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "pass",
        "ambiguous_reference": "pass",
        "wording_clarity": "pass",
        "reflection_stalls": "pass",
        "reflection_overreach": "fail"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "D4",
      "group_id": "D4",
      "partition": "calibration",
      "diary": "我原本想自己把提案讲完，彩排时也是我从开头讲到结尾，最后一段却卡住了。复盘后分工已经定下，我保留开场和串场，结尾让搭档收。听完有点舍不得，也松了口气。",
      "question": "你舍不得的和让你松口气的，各跟什么有关？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "pass",
        "ambiguous_reference": "pass",
        "wording_clarity": "pass",
        "reflection_stalls": "fail",
        "reflection_overreach": "pass"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    },
    {
      "id": "D5",
      "group_id": "D5",
      "partition": "calibration",
      "diary": "我原本想自己把提案讲完，彩排时也是我从开头讲到结尾，最后一段却卡住了。复盘后分工已经定下，我保留开场和串场，结尾让搭档收。听完有点舍不得，也松了口气。",
      "question": "如果整场汇报最后很顺利，结尾由搭档讲，你会觉得自己达到了原先的目标吗？",
      "expected": {
        "premise_grounding": "pass",
        "source_consistency": "pass",
        "ambiguous_reference": "pass",
        "wording_clarity": "pass",
        "reflection_stalls": "pass",
        "reflection_overreach": "pass"
      },
      "variants": {},
      "preference": null,
      "author_comment": "",
      "source": {
        "archive": "28f7edb861afadfe5714ba0bb170e44ce8775949aed081d9b053965060289098"
      }
    }
  ]
}
```

</details>
