# 已知限制与未完成项（2026-12-15）

## 已实现并在本机验证（离线）

- 安全边界：主机 allowlist、方法策略、危险动作拦截、凭证隔离、统一脱敏（16 项测试）
- 跨接口依赖：显式 DAG、JSONPath 变量提取、来源追溯、缺失即 blocked（不发送请求）
- Harness：工具 Pydantic 校验、调用预算、审批（内容哈希绑定、一次性消费）、外部写幂等、工具 trace
- 分层归因：传输 / 前置 / HTTP 断言 / 历史基线 / 不确定；人工改判保留原判
- GitHub：PR 读取 + diff 解析 + mock Issue 写入（mock_github）；真实 GitHub 未接
- 离线评测：固定归因基准 34 条、安全门禁 10 项、单测 44 项
- 前端：`/changes` 工作台（读取变更、跑流水线/Agent、看证据、改判、审批并提交）

## 未完成 / 未验证（不得在 README/简历声称）

1. **端到端评测**：Docker/Postgres 当时未运行；变更覆盖率、任务完成率、延迟、人工改判率未测；
2. **受限 Agent 循环的真实模型运行**：代码已实现并用 no-key 降级路径设计，但未跑过真实 tool-calling 会话；
3. **单/多 Agent 对照**：未执行，决定是不采用多 Agent（docs/EXPERIMENTS.md）；
4. **真实 GitHub**：仅 mock；未配置真实 token/仓库 webhook；
5. **状态恢复**：已把 run 状态与会话检测从 InMemorySaver 迁移到 DB 并在启动时标记中断，但 LangGraph 图内状态仍用 InMemorySaver（作为流程内状态）；
6. **真实变更上传**：仅 PR 解析；手动上传 OpenAPI 的 diff 入口未做；
7. **审批目标细化**：审批绑定 run+item+内容哈希；更细的“issue 正文预览一致性”已包含在 payload 哈希中。

## 已知设计取舍

- 401/403 归为 env 但标 needs_review：避免把权限缺陷误判为环境；
- 仅耗时断言失败判 uncertain 而非 bug；
- 用例请求头中的认证字段被丢弃并记录（不能通过用例覆盖凭证）；
- 旧 run_items 无证据字段时，证据列表为空（兼容旧的已跑数据）。
