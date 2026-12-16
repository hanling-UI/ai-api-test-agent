# 系统架构

> 架构图：[docs/diagrams/architecture.png](diagrams/architecture.png)
>
> 端到端流程图：[docs/diagrams/flow.png](diagrams/flow.png)

## 组件与职责

| 层 | 组件 | 职责 |
|---|---|---|
| 接入 | `FastAPI`、JWT、项目级 RBAC | HTTP API、SSE、`/changes` 工作台 API 和权限校验 |
| 编排 | `app/services/pipeline.py`、`app/graph.py` | 导入、用例、执行、分层归因和缺陷草稿；LangGraph 处理分支与人工确认 |
| 执行 | `app/services/executor.py` | 异步执行、显式依赖 DAG、JSONPath 变量、断言与 blocked 短路 |
| 归因 | `app/services/triage_layers.py` | 传输、前置条件、HTTP 断言、历史基线和不确定层；写入归因证据与规则命中 |
| Agent | `app/agent/` | 可选受限工具循环，通过 OpenAI 兼容 Function Calling 调用 allowlist 工具 |
| 工具层 | `app/tools/` | 加载接口、选择用例、执行回归、查询状态与失败证据、草稿、PR 变更和 Issue 创建 |
| Harness | `app/services/harness.py`、`app/services/safety.py`、`app/services/github.py` | allowlist、方法策略、危险动作拦截、凭证过滤、预算、审批、幂等、trace、恢复和 GitHub 错误分类 |
| 外部 | 被测服务、`mock_github/`、GitHub REST、模型服务 | 被测服务默认本地 mock；GitHub 默认 mock，可切换真实 REST；模型通过 OpenAI 兼容接口接入 |
| 数据 | PostgreSQL、`app/models.py`、`app/migrations.py` | 项目、接口、用例、运行、结果、依赖、变量、工具调用、审批、外部写、变更和审计 |

## 运行模式

| 模式 | 说明 |
|---|---|
| `pipeline` | 默认确定性流水线；模型只用于用例生成、摘要和解释，执行与归因不依赖模型返回 |
| `agent` | 单 Agent 受限工具循环；工具范围由服务端控制，Issue 创建只能走审批流程 |

模型调用失败时，流水线自动降级并继续运行。

## 主要流程

1. 导入 OpenAPI、Postman 集合或 cURL，生成项目接口与基线用例。
2. 读取 GitHub PR 文件 diff，解析受影响的路径和方法，并创建绑定 commit 的变更 run。
3. 执行变更范围用例，按显式依赖 DAG 解析变量；缺失依赖或上游失败的用例标记为 blocked。
4. 对失败结果进行分层归因，保存归因证据、规则命中、是否需要人工复核和自动结论。
5. 人工复核或改判后生成缺陷草稿，经服务端审批并写入 GitHub Issue。

## 安全控制

- 主机 allowlist 限制被测服务地址，方法策略和危险路径规则限制可执行的请求。
- 用例请求头不能覆盖受保护凭证；请求和响应经过统一脱敏后写入运行记录和日志。
- Agent 只能调用服务端注册的工具，工具参数使用 Pydantic 校验，并受项目范围和调用预算约束。
- 审批绑定目标、项目和内容哈希，内容变化后旧审批失效；外部写使用幂等键防止重复创建。
- 工具调用、审批、外部写和关键操作写入数据库和审计日志。
- 服务启动时对中断的运行做状态标记，避免运行悬空。

## 数据模型

表结构、列级迁移和兼容性说明见 [SCHEMA.md](SCHEMA.md)。
