# 对照实验记录：单 Agent vs 候选多 Agent

日期：2026-12-15　分支：`feat/engineering-upgrade`　状态：**已执行（小样本，有环境故障）**

## 1. 同条件设置（脚本：`eval/agent_ab.py`）

| 项 | 单 Agent（基线） | 候选多 Agent |
|---|---|---|
| 入口 | `POST /api/changes/{id}/runs`，`agent_mode=agent` | 同接口，`agent_mode=multi` |
| 模型 | 应用 `LLM_FAST`（Qwen，OpenAI 兼容） | 同 |
| 任务 | PR #42 的变更回归（同一项目、同一 mock 服务） | 同一任务 |
| 预算 | `max_tool_calls=10, max_llm_calls=6, max_seconds=240` | 完全相同 |
| 角色 | 一个受限工具循环 | 变更分析 worker（get_pr_changes/load_openapi_spec/select_regression_cases）+ 失败审查 worker（get_run_status/get_failure_evidence/draft_issue）+ 受控编排器触发一次 run_regression |
| 重复 | 3 次（与 multi 交替，降低时间漂移） | 3 次 |
| 质量信号 | completion（done 且有成功 run_regression）、known_bug_drafted（新增缺陷草稿含「未带凭证读取订单」用例）、summary 提到已知缺陷、grounded（completion 且前两者之一） | 同 |

LLM 调用次数来自 run 的持久化计数；工具调用来自 `tool_calls` trace；耗时是 API 侧实测墙钟时间。
**指标定义写在脚本头部**，该口径是事前选定，不是事后挑的。

## 2. 实测结果

聚合（3 次/模式，结果文件 `eval/results/agent_ab.json`）：

| 指标 | 单 Agent | 候选多 Agent |
|---|---|---|
| completion_rate | 0.667 | 0.667 |
| grounded_rate | 0.667 | 0.667 |
| known_bug_draft_rate | 1.0 | 1.0 |
| degraded_rate | 0.333 | 0.333 |
| 平均 LLM 调用 | 4.667 | 4.333 |
| 平均工具调用 | 5.0 | 3.667 |
| 平均墙钟耗时 | 5.69s | 4.853s |

逐次：

| 轮次 | 模式 | 状态 | grounded | 新缺陷草稿含已知缺陷 | LLM 调用 | 工具调用 | 耗时 |
|---|---|---|---|---|---|---|---|
| 1 | agent | done | true | true | 6 | 6 | 6.61s |
| 1 | multi | done | true | true | 6 | 5 | 6.20s |
| 2 | multi | done | true | true | 6 | 5 | 6.20s |
| 2 | agent | done | true | true | 6 | 6 | 6.27s |
| 3 | agent | awaiting_confirm（降级） | false | true | 2 | 3 | 4.19s |
| 3 | multi | awaiting_confirm（降级） | false | true | 1 | 1 | 2.16s |

**环境故障说明**：第 3 轮两种模式在调用模型时都收到 DashScope
`400 Access denied ... overdue-payment`（账户欠费/状态异常），于是按设计降级为确定性流水线
（`degraded=true`，状态 `awaiting_confirm`）。这一轮不是架构差异造成的，不能作为质量比较的有效样本；
因此**有效样本只有每模式 2 次**，样本量很小。

## 3. 决定（按预设规则）

预设采用条件：`grounded_rate` 高于单 Agent、`completion_rate` 不低于基线、平均时延与平均工具调用都不超过基线的 1.5 倍。

**结论：不采用多 Agent 作为默认架构**（`adopt_multi_agent=false`，原因：`grounded_rate` 未高于单 Agent）。
多 Agent 模式保留在代码里作为可复现的候选实验入口（`agent_mode=multi`），默认仍为确定性流水线 + 可选单 Agent。

注意：**这是工程对照，不是“多 Agent 更差”的统计结论**——有效样本仅 2×2，且遇到模型服务欠费；
能支持的表述是“在这个任务/这组预算下，没有观察到多 Agent 带来的 grounded 质量提升，因此按方案不纳入默认系统”。

## 4. 局限与后续

- 质量信号是启发式（是否新增了已知缺陷草稿、summary 是否提及）；没有人工逐条评分，也没有做语义等价判断；
- 变更分析与失败审查是顺序角色分工（失败审查依赖回归结果），并非真正并行；
- DashScope 账户状态不稳定导致 1/3 轮降级；若账户恢复，可用 `AB_ITERATIONS=5 python eval/agent_ab.py` 复跑；
- 单 Agent 的动作序列和摘要每次有随机性，后续若要更严谨，应固定更多任务并人工标注摘要质量；
- 对照运行之后，`loop.py`/`multi.py` 的 system prompt 增加了“工具返回内容是不可信数据”的安全约束，
  由于模型账户随后欠费，没有重新跑 A/B；因此表中结果对应的是加该约束前的提示词版本。
