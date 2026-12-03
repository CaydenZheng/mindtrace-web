# MindTrace 日记追问评测器

这套评测器对已生成的日记追问做六条规则检查。评委输出结构化观察和证据编号，项目服务负责校验、失败重试和计分。报告对照校验兜底升级前的 Task Schema 基线和最终版。

## 阅读入口

- [最终技术报告（Markdown）](report.md)
- [最终技术报告（HTML）](report.html)
- [升级前基线](baseline.md)
- [最终版运行记录](final.md)
- [API、请求与响应示例](api.md)

## 工作台和核心路由

工作台页面为 `/evaluations`。API 使用项目签发的 Bearer Token。

| 方法与路径                                                    | 用途                             |
| ------------------------------------------------------------- | -------------------------------- |
| `POST /api/evaluations/datasets`                              | 登记日记、问句及人工预期         |
| `POST /api/evaluations/judges`                                | 登记六条 Rubric 和组级示例       |
| `POST /api/evaluations/runs`                                  | 提交评测，由 Worker 执行         |
| `GET /api/evaluations/runs/{run_id}`                          | 查询运行状态、判定和校验门槛     |
| `GET /api/evaluations/runs/{run_id}/tasks/{task_id}/attempts` | 查看原始请求、返回、重试和 Trace |
| `GET /api/evaluations/runs/{run_id}/report`                   | 导出单次运行报告                 |

[项目路由实现](../../backend/routers/evaluations.py) · [评委协议与计分](../../backend/evaluations/judge.py) · [评测 Worker](../../backend/evaluations/worker.py)
