# 已知限制与未完成项（api-test-agent，2026-12-15）

## 已完成并有证据

- 安全边界：主机 allowlist、方法策略、危险动作拦截、凭证隔离、统一脱敏（16 项测试 + 安全门禁 10/10）；
- 跨接口依赖：显式 DAG、JSONPath 变量与来源追溯、缺失/上游失败/环 → blocked（不发请求）；
- Harness：工具 Pydantic 校验、预算（工具/模型调用/秒）、审批（目标+内容哈希、一次性消费）、外部写幂等、工具 trace、启动中断标记、审计；
- 分层证据归因（传输/前置/HTTP断言/历史基线/不确定）、人工改判保留自动结论；
- GitHub：PR 读取 + diff 解析（含字段级变化）；mock 测试 + 真实私有仓库联调（PR #1 读取、审批后创建 Issue #3，见 `eval/results/github_live.json`）；
- 评测：34 条归因基准、10 项安全门禁、11 类端到端（单次 11/11）、指标快照、单/多 Agent 对照（小样本，已执行）；
- 交付物：架构图/流程图已按改造后重画（`docs/images/`）；`docs/FAILURES.md`、`docs/ARCHITECTURE.md`、`docs/EVAL.md`、`docs/SCHEMA.md`、`docs/DEMO.md`、`docs/EXPERIMENTS.md` 已更新；
- 自动化：`python -m pytest tests eval/test_metrics.py -q` → 44 passed。

## 仍未验证 / 未做（不得在 README/简历声称）

1. **真实 GitHub 的边界**：已实测单仓库（私有测试仓库）PR 读取、diff 解析与审批后创建 Issue；未验证真实 403/429、多仓库/组织权限、webhook、PR 评论/自动触发（后两者未实现）；
2. **统计稳定性**：11 类端到端是单次运行；重复测量下的完成率、P50/P95、人工改判率仍未统计；
3. **成本**：LLM/API 费用未计量，只有调用次数、工具次数与耗时；
4. **归因基准**：34 条是与规则同源构造的固定回归集，不是独立标注，不能外推准确率；
5. **状态恢复**：run 状态在 DB 维护、启动时标记中断；LangGraph 图内检查点仍是 InMemorySaver，未做完整重启恢复演练；
6. **手动上传 OpenAPI diff**：只支持 PR 解析，手动上传变更入口未做；
7. **多 Agent**：工程对照每组 5 次（全部有效；首轮曾因 DashScope 欠费降级，账户恢复后用最新代码复跑替代）；completion/grounded 两者均 1.0、多 Agent 工具调用 5.0 vs 5.4，未观察到 grounded 质量提升，按预设规则**不采用为默认**。样本仍小、任务单一，不要把实验模式说成"已上线多 Agent"；
8. **模型摘要**：摘要只作解释，可能误述归因；以规则 verdict/证据为准。模型服务故障时自动降级（`degraded=true`）；
9. **人工复核率**：当前数据库快照中人工改判为 0（尚未做人工复核），不能当作“规则无误报”。

## 已知设计取舍

- 401/403 归为 env 但标 needs_review：避免把权限缺陷误判为环境；
- 仅耗时断言失败判 uncertain 而非 bug；
- 用例请求头中的认证字段被丢弃并记录（不能通过用例覆盖凭证）；
- 旧 run_items 无证据字段时证据列表为空（兼容旧数据）；
- 新项目 `auth_token` 默认改为空（避免把 mock-token 发给真实服务），演示项目由 bootstrap 显式设置；
- Agent 模式是可选模式，主流程默认确定性流水线（模型不可用时仍能执行与归因）。
