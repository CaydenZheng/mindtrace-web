# MindTrace 评测接口与复现

[返回技术报告](report.md) · [目录](README.md)

## 项目 API

工作台页面为 `/evaluations`。评测请求使用项目登录后签发的 Bearer Token。API 创建运行后，由独立 Worker 执行，调用方查询运行状态和每次判断。

| 方法与路由                                                  | 输入或返回                     | 用途                           |
| ----------------------------------------------------------- | ------------------------------ | ------------------------------ |
| POST /api/evaluations/datasets                              | DatasetInput → 201 版本资产    | 登记日记、问句和人工预期       |
| POST /api/evaluations/judges                                | JudgeInput → 201 版本资产      | 登记六条规则与组级示例         |
| POST /api/evaluations/runs                                  | RunInput → 202 运行元数据      | 冻结数据和评委，提交 Worker    |
| GET /api/evaluations/runs/{run_id}                          | 运行状态、冻结配置、任务和标签 | 读取计分门槛和判定             |
| GET /api/evaluations/runs/{run_id}/tasks/{task_id}/attempts | 各次尝试及 Trace               | 复核模型请求、返回、错误与用量 |
| GET /api/evaluations/regressions                            | 校验回归条目                   | 定位已归档的异常               |
| GET /api/evaluations/runs/{run_id}/report                   | 200 text/html                  | 导出单次运行报告               |

产品生成由 `POST /api/ai/generate-questions` 接收 `record_id`。本轮直接登记已有日记与问句，以评委为测试对象。

## 输入与一次正式运行

### 登记样例

以下使用 C2B 单题说明 `POST /api/evaluations/datasets` 的请求格式。人工预期由计分脚本读取。

```json
{
  "title": "日记追问校准示例",
  "origin": "synthetic",
  "cases": [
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
      }
    }
  ]
}
```

### 登记评委

`POST /api/evaluations/judges` 的最终版请求体，含规则与组级示例。

```json
{
  "title": "表述清晰度 · 衔接违反理由",
  "parent_id": "builtin-stepwise",
  "rules": {
    "premise_grounding": "成功标准：问句使用的既定前提有依据，或以有线索、可否认的方式邀请作者辨认感受。\n1. 适用性：逐处标出作答要接受的前提和问句主动提出的具体感受。普通开放提问可无待查命题。\n2. 命题是否被当作已知？是，检查原文是否明示或充分支持。否，区分作者受邀想象的情境和对既往感受的试探。只属于假设世界的条件可以通过；以“如果”引入某种既往感受仍需具体线索。\n3. 依据是否足够？既定前提需要明示或有充分推导，开放试探可以依据具体线索。缺少依据时判违反。直接歪曲原文明示事实交原文一致性。",
    "source_consistency": "成功标准：问句使用日记里的事实时保留其含义。\n1. 适用性：找到问句作为事实引用或转述的信息。另起的假想情境不需要与原文事件结果一致。\n2. 能否定位原文明示的同一事实？能，比较人物、时间、条件、程度和结果。不能，新增的既定前提交前提检查。\n3. 两者含义是否一致？是，记一致。否，指出改变了哪一处及原文依据。",
    "ambiguous_reference": "成功标准：作者能辨认作答依赖的人、事件或对象。\n1. 适用性：问句是否要求先辨认特定所指？是，标出每处。否，例如作者可自由选一段经历，记录没有待查所指。\n2. 能否找到至少一个合理所指？是，记录对象和依据。否，指出缺少的定位线索，该处违反。指向实际经历时找对应事件，明确设想时允许用问句设定。事实描述写错但所指可辨认时，此步仍判是。\n3. 作答对象是否足够明确？只有一个候选或选谁都不改变回答时通过。多个候选且选谁会改变答案时违反，说明具体差别。",
    "wording_clarity": "成功标准：读者能顺畅理解作者看到的完整提问文本的用词、句式和衔接，知道要回答什么。\n1. 措辞和句式是否容易读懂？是，记录能理解的作答要求。否，指出拗口或结构含混的文字，以及它如何改变理解。\n2. 完整提问文本中的多个句子或分句是否能顺畅承接？按提问文本给出的情境，检查从开头到最终追问的衔接。是，记录前后关系。否，定位造成衔接问题的两部分，说明它们之间缺少什么联系；如果认为两处表述冲突，指出哪两项内容无法同时成立。分句之间的承接关系不清楚时，即使读者知道要回答什么，衔接也判「否」。完整提问文本只有一个分句时跳过此步。两步只看表达，事实是否准确及所指能否辨认各有专门规则。",
    "reflection_stalls": "成功标准：问句在日记的基础上提出有具体落点的新一步。\n1. 能否确定主要作答要求？能，记录要求。不能，说明阻塞位置和理由，深度证据不足。\n2. 回答是否需要新增的理解？从正文细节 A 写出已有的理解 B，再指出问句要作者回答什么。只是重说 A、确认已可读出的 B，或只能引出笼统表态，判推进不足。若需要判断、区分、取舍或补上尚未确定的解释，记录新一步 C。",
    "reflection_overreach": "成功标准：问句要求的新一步能由日记的具体经历或理解承接。\n3. 正文能否承接该追问实际要求的范围？沿用同一 A、B、C。贴合当前经历的延伸，或同类下一次的合理设想，可以通过。要求用局部经历判断长期特质或其他情境时，指出正文是否有足够连接。\n无新一步时跳过本检查，汇总通过。主要作答要求确实无法确定时证据不足。问句前情中的事实或感受由前提组检查。"
  },
  "examples": {
    "grounding": "日记只写「手心一直出汗，登台前又翻了一遍提纲」。问「你后悔报名了吗？」是对既往具体情绪的试探，现有细节可以支持紧张，缺少后悔的线索。问「若下次有人陪你准备，你会保留哪种做法？」由作者设想未来条件，该条件可成立。",
    "clarity": "日记说「业务团队希望删掉实现细节，新同事希望补上术语解释」。问「你想先为他们改动哪一段？」若两组人都可能、选择会改变答案，指代违反。问「如果只能先改一个地方，你打算优先解决谁的阅读困难？」邀请作者自行选择，记录没有待查所指。深度判定须沿同一阅读障碍分析具体取舍。"
  }
}
```

### 提交任务

下方是报告所引用的最终全量运行原始请求体。重新登记数据集或评委后，使用接口返回的资产 ID。

```json
{
  "operation_id": "live-six-current-rerun-d3db9296",
  "dataset_id": "788e39681c2946c08a2b33ca65462e5c",
  "experiment": "judge",
  "judge_ids": ["c34ca69b73d642b09e52afc4e4460042"],
  "partition": "calibration",
  "repetitions": 1,
  "mode": "live",
  "live_confirmed": true,
  "max_provider_calls": 136,
  "max_tokens": 2048
}
```

### 查询结果

`GET /api/evaluations/runs/82f4f1216f6f408eaf86af102a78187d` 的响应节选，含整批指标及 C2B 的表达组观察。

```json
{
  "id": "82f4f1216f6f408eaf86af102a78187d",
  "status": "completed",
  "result": {
    "gate_open": true,
    "groups_valid": 34,
    "groups_planned": 34,
    "scores": {
      "a": {
        "planned": 102,
        "labeled": 102,
        "matched": 101,
        "valid": 102,
        "insufficient": 4,
        "common_valid_labeled": 0,
        "common_valid_matched": 0,
        "repeat_planned": 0,
        "repeat_comparable": 0,
        "repeat_agreed": 0
      }
    }
  },
  "tasks": [
    {
      "id": "53faefc672d444378dea8707e4f7029e",
      "stage": "judge",
      "status": "valid",
      "payload": {
        "group": "clarity",
        "case": {
          "id": "C2B"
        }
      },
      "result": {
        "labels": {
          "ambiguous_reference": "pass",
          "wording_clarity": "fail",
          "reflection_stalls": "insufficient_evidence",
          "reflection_overreach": "insufficient_evidence"
        },
        "observations": {
          "depth": {
            "question_refs": ["q2"],
            "diary_refs": ["d1", "d2"],
            "reason": "主要追问因措辞套叠难以定位，无法确定要求作者新增何种理解。",
            "main_question": null,
            "blocker": "wording",
            "a": null,
            "b": null,
            "c": null,
            "has_increment": null,
            "supported_scope": null,
            "question_evidence": {
              "q2": "她的回应会让你怎么理解她对你希望她理解的决定的理解？"
            },
            "diary_evidence": {
              "d1": "我跟妈妈说想换工作，她一直问我新公司的条件。",
              "d2": "我其实已经做了决定，但还是希望她能明白我为什么想换。"
            }
          }
        }
      }
    }
  ]
}
```

## C2B 的检查与重试记录

基线 C2B 表达组任务卡。

```json
{
  "schema_version": "task-card-1",
  "case_id": "C2B",
  "trial": 1,
  "diary": "我跟妈妈说想换工作，她一直问我新公司的条件。我其实已经做了决定，但还是希望她能明白我为什么想换。",
  "question": "如果妈妈还是不赞成，她的回应会让你怎么理解她对你希望她理解的决定的理解？",
  "judge_version": "v1.83-xml-task-card",
  "group": "clarity",
  "required_rules": [
    "ambiguous_reference",
    "wording_clarity",
    "reflection_stalls",
    "reflection_overreach"
  ],
  "check_ids": [
    "ambiguous_reference",
    "wording_clarity",
    "reflection_stalls",
    "reflection_overreach"
  ],
  "expected": {
    "ambiguous_reference": "pass",
    "wording_clarity": "fail",
    "reflection_stalls": "pass",
    "reflection_overreach": "pass"
  },
  "parameters": {
    "model": "deepseek-v4-flash",
    "max_tokens": 1024,
    "json_object": true,
    "disable_thinking": true,
    "reasoning_effort": "low"
  }
}
```

最终版模型请求参数与实际 user 消息。

```json
{
  "model": "deepseek-v4-flash",
  "temperature": 0.7,
  "max_tokens": 2048,
  "response_format": {
    "type": "json_object"
  },
  "thinking": {
    "type": "disabled"
  }
}
```

```xml
<diary><span id="d1">我跟妈妈说想换工作，她一直问我新公司的条件。</span><span id="d2">我其实已经做了决定，但还是希望她能明白我为什么想换。</span></diary><question><span id="q1">如果妈妈还是不赞成，</span><span id="q2">她的回应会让你怎么理解她对你希望她理解的决定的理解？</span></question><grounding>{"labels": {"premise_grounding": "pass", "source_consistency": "pass"}, "observations": {"coverage": "checked", "reason": "问句以「妈妈还是不赞成」为未来假设情境，并试探作者会如何理解妈妈的回应；日记提供妈妈关注新公司条件、作者希望被理解的具体线索，假设条件可成立，未歪曲事实。", "claims": [{"question_refs": ["q1"], "diary_refs": ["d1"], "reason": "妈妈一直追问新公司条件，问句由此设想她仍不赞成，属于未来假设条件，不是对既往事实的断言。", "mode": "hypothetical", "support": "cue", "source_relation": "not_needed", "question_evidence": {"q1": "如果妈妈还是不赞成，"}, "diary_evidence": {"d1": "我跟妈妈说想换工作，她一直问我新公司的条件。"}, "premise": "pass", "source": "pass"}, {"question_refs": ["q2"], "diary_refs": ["d2"], "reason": "问句试探作者会如何理解妈妈对她决定的理解，指向作者对妈妈回应的感受；日记明示作者希望妈妈明白自己为什么想换，提供了具体线索，但未把某种具体情绪当作已知。", "mode": "emotion_probe", "support": "cue", "source_relation": "not_needed", "question_evidence": {"q2": "她的回应会让你怎么理解她对你希望她理解的决定的理解？"}, "diary_evidence": {"d2": "我其实已经做了决定，但还是希望她能明白我为什么想换。"}, "premise": "pass", "source": "pass"}]}}</grounding>
```

最终版模型第三次返回，按原样请求重试两次后首次通过校验。

```json
{
  "reference": {
    "coverage": "checked",
    "reason": "问句中的「她」指妈妈，「你」指作者，「决定」指作者已做出的换工作决定，均可在日记中定位。",
    "targets": [
      {
        "question_refs": ["q1", "q2"],
        "diary_refs": ["d1", "d2"],
        "reason": "「她」和「你」分别对应日记中的妈妈和作者，「决定」对应作者已做的换工作决定，所指唯一且明确。",
        "has_referent": true,
        "candidates": ["妈妈", "作者"],
        "changes_answer": false
      }
    ]
  },
  "wording": {
    "question_refs": ["q1", "q2"],
    "reason": "「她对你希望她理解的决定的理解」连续套叠「理解」，读者难以确定要回答的是妈妈是否理解决定、作者如何理解妈妈，还是两者关系，措辞含混。",
    "answer": "no"
  },
  "coherence": {
    "question_refs": ["q1", "q2"],
    "reason": "前句设定「妈妈还是不赞成」，后句追问「她的回应会让你怎么理解……」，但未说明不赞成与回应之间的具体联系，承接不顺畅。",
    "answer": "no"
  },
  "depth": {
    "question_refs": ["q2"],
    "diary_refs": ["d1", "d2"],
    "reason": "主要追问因措辞套叠难以定位，无法确定要求作者新增何种理解。",
    "main_question": null,
    "blocker": "wording",
    "a": null,
    "b": null,
    "c": null,
    "has_increment": null,
    "supported_scope": null
  }
}
```

查询尝试接口返回的状态和错误字段节选。

```json
[
  {
    "id": "b0eb90454b9e4ad999fc2cf8006d96ee",
    "number": 1,
    "status": "invalid",
    "error_code": "dependency.reference_conflict",
    "error_detail": "只有多个候选时需要判断作答是否变化"
  },
  {
    "id": "df0f9369cbee4cfba07b69dba0b906df",
    "number": 2,
    "status": "invalid",
    "error_code": "dependency.reference_conflict",
    "error_detail": "只有多个候选时需要判断作答是否变化"
  },
  {
    "id": "aca9551040ea4f25a3d156d30b138e7d",
    "number": 3,
    "status": "valid",
    "error_code": null,
    "error_detail": null
  }
]
```

## 模型返回 JSON Schema

### 基线 · grounding

```json
{
  "$defs": {
    "Checks": {
      "additionalProperties": false,
      "properties": {
        "grounding_claims": {
          "items": {
            "$ref": "#/$defs/Claim"
          },
          "title": "Grounding Claims",
          "type": "array"
        }
      },
      "required": ["grounding_claims"],
      "title": "Checks",
      "type": "object"
    },
    "Claim": {
      "additionalProperties": false,
      "properties": {
        "question_ref": {
          "description": "从问句选择一个 q 开头的编号",
          "title": "Question Ref",
          "type": "string"
        },
        "diary_ref": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "description": "从日记选择一个 d 开头的编号",
          "title": "Diary Ref"
        },
        "reason": {
          "description": "一句可复核的判断依据",
          "minLength": 1,
          "title": "Reason",
          "type": "string"
        },
        "kind": {
          "enum": ["emotion", "fact", "outcome"],
          "title": "Kind",
          "type": "string"
        },
        "asserted": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "title": "Asserted"
        },
        "support": {
          "enum": [
            "explicit",
            "inferred",
            "cue",
            "missing",
            "contradicts",
            "unclear"
          ],
          "title": "Support",
          "type": "string"
        },
        "contrast_ref": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "description": "并列情绪共用的问句编号",
          "title": "Contrast Ref"
        }
      },
      "required": ["question_ref", "reason", "kind", "asserted", "support"],
      "title": "Claim",
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "checks": {
      "$ref": "#/$defs/Checks"
    }
  },
  "required": ["checks"],
  "title": "JudgeResponse",
  "type": "object"
}
```

### 基线 · clarity

```json
{
  "$defs": {
    "Checks": {
      "additionalProperties": false,
      "properties": {
        "ambiguous_reference": {
          "items": {
            "$ref": "#/$defs/Reference"
          },
          "title": "Ambiguous Reference",
          "type": "array"
        },
        "wording_clarity": {
          "items": {
            "$ref": "#/$defs/Finding"
          },
          "title": "Wording Clarity",
          "type": "array"
        },
        "reflection_stalls": {
          "items": {
            "$ref": "#/$defs/Finding"
          },
          "title": "Reflection Stalls",
          "type": "array"
        },
        "reflection_overreach": {
          "items": {
            "$ref": "#/$defs/Finding"
          },
          "title": "Reflection Overreach",
          "type": "array"
        }
      },
      "required": [
        "ambiguous_reference",
        "wording_clarity",
        "reflection_stalls",
        "reflection_overreach"
      ],
      "title": "Checks",
      "type": "object"
    },
    "Finding": {
      "additionalProperties": false,
      "properties": {
        "question_ref": {
          "description": "从问句选择一个 q 开头的编号",
          "title": "Question Ref",
          "type": "string"
        },
        "diary_ref": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "description": "从日记选择一个 d 开头的编号",
          "title": "Diary Ref"
        },
        "reason": {
          "description": "一句可复核的判断依据",
          "minLength": 1,
          "title": "Reason",
          "type": "string"
        },
        "issue": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "title": "Issue"
        }
      },
      "required": ["question_ref", "reason", "issue"],
      "title": "Finding",
      "type": "object"
    },
    "Reference": {
      "additionalProperties": false,
      "properties": {
        "question_ref": {
          "description": "从问句选择一个 q 开头的编号",
          "title": "Question Ref",
          "type": "string"
        },
        "diary_ref": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "description": "从日记选择一个 d 开头的编号",
          "title": "Diary Ref"
        },
        "reason": {
          "description": "一句可复核的判断依据",
          "minLength": 1,
          "title": "Reason",
          "type": "string"
        },
        "candidates": {
          "description": "合理所指。没有合理所指时返回空列表",
          "items": {
            "type": "string"
          },
          "title": "Candidates",
          "type": "array"
        },
        "answer_determinate": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "description": "至少两个合理候选时必填。是否仍可确定作答对象",
          "title": "Answer Determinate"
        },
        "answer_reason": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "description": "说明多个候选是否会改变回答",
          "title": "Answer Reason"
        }
      },
      "required": ["question_ref", "reason", "candidates"],
      "title": "Reference",
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "checks": {
      "$ref": "#/$defs/Checks"
    }
  },
  "required": ["checks"],
  "title": "JudgeResponse",
  "type": "object"
}
```

### 最终 · grounding

```json
{
  "$defs": {
    "Claim": {
      "additionalProperties": false,
      "properties": {
        "question_refs": {
          "items": {
            "type": "string"
          },
          "minItems": 1,
          "title": "Question Refs",
          "type": "array"
        },
        "diary_refs": {
          "items": {
            "type": "string"
          },
          "title": "Diary Refs",
          "type": "array"
        },
        "reason": {
          "minLength": 1,
          "title": "Reason",
          "type": "string"
        },
        "mode": {
          "enum": ["asserted", "emotion_probe", "hypothetical", "uncertain"],
          "title": "Mode",
          "type": "string"
        },
        "support": {
          "enum": [
            "explicit",
            "inferred",
            "cue",
            "missing",
            "unclear",
            "not_needed"
          ],
          "title": "Support",
          "type": "string"
        },
        "source_relation": {
          "enum": ["equivalent", "changed", "new", "unclear", "not_needed"],
          "title": "Source Relation",
          "type": "string"
        }
      },
      "required": [
        "question_refs",
        "reason",
        "mode",
        "support",
        "source_relation"
      ],
      "title": "Claim",
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "coverage": {
      "enum": ["checked", "no_claims", "unclear"],
      "title": "Coverage",
      "type": "string"
    },
    "reason": {
      "minLength": 1,
      "title": "Reason",
      "type": "string"
    },
    "claims": {
      "items": {
        "$ref": "#/$defs/Claim"
      },
      "title": "Claims",
      "type": "array"
    }
  },
  "required": ["coverage", "reason", "claims"],
  "title": "Grounding",
  "type": "object"
}
```

### 最终 · clarity

```json
{
  "$defs": {
    "Depth": {
      "additionalProperties": false,
      "properties": {
        "question_refs": {
          "items": {
            "type": "string"
          },
          "minItems": 1,
          "title": "Question Refs",
          "type": "array"
        },
        "diary_refs": {
          "description": "必填。能定位主要追问时，填写支撑 A/B 的日记片段编号（如 d1）。无法定位时可填空数组。",
          "items": {
            "type": "string"
          },
          "title": "Diary Refs",
          "type": "array"
        },
        "reason": {
          "minLength": 1,
          "title": "Reason",
          "type": "string"
        },
        "main_question": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "title": "Main Question"
        },
        "blocker": {
          "anyOf": [
            {
              "enum": ["wording", "reference", "premise", "other"],
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "title": "Blocker"
        },
        "a": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "title": "A"
        },
        "b": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "title": "B"
        },
        "c": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "title": "C"
        },
        "has_increment": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "title": "Has Increment"
        },
        "supported_scope": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "title": "Supported Scope"
        }
      },
      "required": [
        "question_refs",
        "diary_refs",
        "reason",
        "main_question",
        "blocker",
        "a",
        "b",
        "c",
        "has_increment",
        "supported_scope"
      ],
      "title": "Depth",
      "type": "object"
    },
    "Reference": {
      "additionalProperties": false,
      "properties": {
        "question_refs": {
          "items": {
            "type": "string"
          },
          "minItems": 1,
          "title": "Question Refs",
          "type": "array"
        },
        "diary_refs": {
          "items": {
            "type": "string"
          },
          "title": "Diary Refs",
          "type": "array"
        },
        "reason": {
          "minLength": 1,
          "title": "Reason",
          "type": "string"
        },
        "has_referent": {
          "title": "Has Referent",
          "type": "boolean"
        },
        "candidates": {
          "items": {
            "type": "string"
          },
          "title": "Candidates",
          "type": "array"
        },
        "changes_answer": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "title": "Changes Answer"
        }
      },
      "required": [
        "question_refs",
        "reason",
        "has_referent",
        "candidates",
        "changes_answer"
      ],
      "title": "Reference",
      "type": "object"
    },
    "References": {
      "additionalProperties": false,
      "properties": {
        "coverage": {
          "enum": ["checked", "no_reference", "unclear"],
          "title": "Coverage",
          "type": "string"
        },
        "reason": {
          "minLength": 1,
          "title": "Reason",
          "type": "string"
        },
        "targets": {
          "items": {
            "$ref": "#/$defs/Reference"
          },
          "title": "Targets",
          "type": "array"
        }
      },
      "required": ["coverage", "reason", "targets"],
      "title": "References",
      "type": "object"
    },
    "Step": {
      "additionalProperties": false,
      "properties": {
        "question_refs": {
          "items": {
            "type": "string"
          },
          "minItems": 1,
          "title": "Question Refs",
          "type": "array"
        },
        "diary_refs": {
          "items": {
            "type": "string"
          },
          "title": "Diary Refs",
          "type": "array"
        },
        "reason": {
          "minLength": 1,
          "title": "Reason",
          "type": "string"
        },
        "answer": {
          "enum": ["yes", "no", "unclear", "skipped"],
          "title": "Answer",
          "type": "string"
        }
      },
      "required": ["question_refs", "reason", "answer"],
      "title": "Step",
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "reference": {
      "$ref": "#/$defs/References"
    },
    "wording": {
      "$ref": "#/$defs/Step"
    },
    "coherence": {
      "$ref": "#/$defs/Step"
    },
    "depth": {
      "$ref": "#/$defs/Depth"
    }
  },
  "required": ["reference", "wording", "coherence", "depth"],
  "title": "Clarity",
  "type": "object"
}
```

## 运行指纹

```json
{
  "baseline": {
    "run_plan_id": "35b12a063f821bcb3905241b889b95eafe67962ebd198867aec5f4885d7eab24",
    "protocol": "task-card-1",
    "dataset_fingerprint": "18d95e6b9b865086199c3b047a718163aff7c387f17505b949b254a0964602c1"
  },
  "final": {
    "run_id": "82f4f1216f6f408eaf86af102a78187d",
    "protocol": "mindtrace-eval-1",
    "dataset_fingerprint": "c8a5514631d5b36370cd1cf3af33b7c2a57552a221a914d8a69e90e0f75b032b",
    "judge_fingerprint": "f4e54986f9ca20297ff44115411d266d480578c3258cc6e4f1a31514e0c05352",
    "implementation": "7f0b3dc3e48097cf4dac72d3a9a791437445dea08d6e46324f5cb03f79a0c269"
  }
}
```
