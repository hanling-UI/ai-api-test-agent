# 对照实验记录：单 Agent vs 候选多 Agent

日期：2026-12-15　分支：`feat/engineering-upgrade`　状态：**已执行并复跑（每模式 5 次，全部有效）**

## 1. 同条件设置（脚本：`eval/agent_ab.py`）

| 项 | 单 Agent（基线） | 候选多 Agent |
|---|---|---|
| 入口 | `POST /api/changes/{id}/runs`，`agent_mode=agent` | 同接口，`agent_mode=multi` |
| 模型 | 应用 `LLM_FAST`（Qwen，OpenAI 兼容） | 同 |
| 任务 | PR #42 的变更回归（同一项目、同一 mock 服务） | 同一任务 |
| 预算 | `max_tool_calls=10, max_llm_calls=6, max_seconds=240` | 完全相同 |
| 角色 | 一个受限工具循环 | 变更分析 worker（get_pr_changes/load_openapi_spec/select_regression_cases）+ 失败审查 worker（get_run_status/get_failure_evidence/draft_issue）+ 受控编排器触发一次 run_regression |
| 重复 | 5 次（与 multi 交替，降低时间漂移） | 5 次 |
| 质量信号 | completion（done 且有成功 run_regression）、known_bug_drafted（新增缺陷草稿含「未带凭证读取订单」用例）、summary 提到已知缺陷、grounded（completion 且前两者之一） | 同 |

LLM 调用次数来自 run 的持久化计数；工具调用来自 `tool_calls` trace；耗时是 API 侧实测墙钟时间。
**指标定义写在脚本头部**，该口径是事前选定，不是事后挑的。

> 首轮 A/B 时 DashScope 因账户欠费在第 3 轮返回 400 导致两种模式降级；用户恢复账户后，
> 用最新代码（含“工具结果不可信”提示词约束）以 `AB_ITERATIONS=5` 重跑。下面是复跑结果，上一轮降级数据不用于结论。

## 2. 实测结果

聚合（5 次/模式，结果文件 `eval/results/agent_ab.json`）：

| 指标 | 单 Agent | 候选多 Agent |
|---|---|---|
| completion_rate | 1.0 | 1.0 |
| grounded_rate | 1.0 | 1.0 |
| known_bug_draft_rate | 1.0 | 1.0 |
| degraded_rate | 0.0 | 0.0 |
| 平均 LLM 调用 | 6.0 | 6.0 |
| 平均工具调用 | 5.4 | 5.0 |
| 平均失败工具调用 | 0.0 | 0.0 |
| 平均墙钟耗时 | 6.392s | 6.198s |

10 次运行全部 `status=done`、`grounded=true`、新增缺陷草稿含已知缺陷；逐次明细在
`eval/results/agent_ab.json` 的 `rows` 中（单 Agent 工具调用 5/5/6/5/6，多 Agent 全部 5；LLM 调用均为 6）。

## 3. 决定（按预设规则）

预设采用条件：`grounded_rate` 高于单 Agent、`completion_rate` 不低于基线、平均时延与平均工具调用都不超过基线的 1.5 倍。

**结论：不采用多 Agent 作为默认架构**（`adopt_multi_agent=false`，原因：`grounded_rate` 未高于单 Agent）。
多 Agent 模式保留在代码里作为可复现的候选实验入口（`agent_mode=multi`），默认仍为确定性流水线 + 可选单 Agent。

本次多 Agent 平均少 0.4 次工具调用、耗时略低（约 3%），但在本任务上没有带来 completion/grounded 的质量提升；
按方案“质量/覆盖/可靠性收益需抵消成本”，不纳入默认系统。

## 4. 局限与后续

- 质量信号是启发式（是否新增了已知缺陷草稿、summary 是否提及）；没有人工逐条评分，也没有做语义等价判断；
- 变更分析与失败审查是顺序角色分工（失败审查依赖回归结果），并非真正并行；
- 任务只有 PR #42 一个变更场景；样本 5×2，不能当成统计显著性结论；
- 单 Agent 的动作序列和摘要每次有随机性，后续若要更严谨，应固定更多任务并人工标注摘要质量。
