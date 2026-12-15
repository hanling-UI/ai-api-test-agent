# 架构与流程（改造后）

日期：2026-12-15　分支：`feat/engineering-upgrade`

> 图已按改造后的实现重画（不是改造前的旧图）：
>
> - 架构图：[docs/images/architecture.png](images/architecture.png)
> - 端到端流程图：[docs/images/flow.png](images/flow.png)
>
> 两图覆盖：PR/变更触发、绑定 commit 的回归、依赖与变量来源、安全边界、受限 Agent 工具层、Harness、分层证据归因、人工审批/幂等与评测门禁。

## 1. 组件与职责

| 层 | 组件 | 职责 |
|---|---|---|
| 接入 | `FastAPI` + JWT + 项目级 RBAC | HTTP API、SSE、`/changes` 工作台 API；写请求先鉴权 |
| 编排 | `app/services/pipeline.py`、`app/graph.py` | 固定阶段：导入 → 用例 → 执行 → 分层归因 → 草稿；LangGraph 负责分支/循环/中断 |
| 执行 | `app/services/executor.py` | 异步并发、显式依赖 DAG、路径/JSONPath 变量与来源、断言、blocked 短路 |
| 归因 | `app/services/triage_layers.py` | 传输/前置/HTTP断言/历史基线/不确定；落 `verdict_evidence`、`rule_hits`、`needs_review` |
| Agent（可选） | `app/agent/loop.py`（单）、`app/agent/multi.py`（候选多，不默认） | OpenAI 兼容 Function Calling；只能调 allowlist 工具；模型不可用自动降级 |
| 工具层 | `app/tools/__init__.py` | 8 个工具（load/select/run/get_run/get_failure_evidence/draft/get_pr_changes/create_issue）；Pydantic 入参；统一 `execute_tool` |
| Harness | `app/services/harness.py`、`app/services/safety.py`、`app/services/github.py` | allowlist、方法策略、危险动作、凭证过滤与脱敏、预算、审批、幂等、trace、启动恢复、GitHub 错误分类 |
| 外部 | 被测 mock、`mock_github/`、真实 GitHub REST（开关）、DashScope（Qwen） | 被测服务默认本地 mock；GitHub 默认 mock，可切真实 api.github.com（PR 读取 + 审批后建 Issue 已联调）；LLM 走 OpenAI 兼容接口 |
| 数据 | PostgreSQL（`app/models.py`）、`app/migrations.py` | 项目/接口/用例/运行/结果/依赖/变量/工具调用/审批/外部写/变更/审计；无 Alembic，幂等迁移 |
| 评测 | `eval/` | 34 条归因基准、10 项安全门禁、11 类端到端、指标快照、单/多 Agent 对照 |

## 2. 运行模式

| `agent_mode` | 说明 |
|---|---|
| `pipeline`（默认） | 确定性流水线；模型只用于用例生成与草稿/解释；不依赖模型也可执行与归因 |
| `agent` | 单 Agent 受限工具循环（默认 allowlist 6 个工具；`create_issue` 只能走审批 API） |
| `multi` | **候选对照架构**：变更分析 worker + 失败审查 worker + 受控编排器；同预算对照后**未采用**（见 `docs/EXPERIMENTS.md`），默认不使用 |

## 3. 安全与 Harness 控制点

服务端强制：主机 allowlist（旧项目启动回填）、方法策略（DELETE 默认拒绝）、危险路径、用例头不能覆盖凭证、统一脱敏、工具参数校验、目标/项目范围限制、预算（工具次数/模型调用/秒数）、审批（目标+内容哈希、一次性）、外部写幂等、trace（脱敏）、启动中断标记、审计日志。

## 4. 评测与可复现

- 一键启动：`run_demo.bat` / `run_demo.py`（容器 Postgres 5434 + mock 9000/9100 + 应用 8000）；
- 干净库即可生成 16 个演示接口、12 条确定性用例；`eval/e2e_eval.py` 11/11；
- 自动化：`python -m pytest tests eval/test_metrics.py -q` → 44 passed；
- 端到端/归因/指标口径见 `docs/EVAL.md`；失败处理见 `docs/FAILURES.md`；限制见 `docs/LIMITS.md`。
