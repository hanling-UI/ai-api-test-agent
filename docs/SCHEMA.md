# 数据库变更说明（api-test-agent）

机制：仓库没有 Alembic。新增表由 `Base.metadata.create_all` 自动创建；已有表的新增列由
`app/migrations.py::run_migrations` 在启动时做幂等 `ALTER TABLE ADD COLUMN`（列不存在才执行）。
旧项目 `allowed_hosts` 为空时回填 `base_url` 的主机（兼容旧数据）。

## 新增表

| 表 | 用途 | 关键列 |
|---|---|---|
| `case_dependencies` | 用例的显式跨步骤依赖 | case_id, source_case_id, var_name, json_path |
| `run_variables` | 变量值与来源追溯 | run_id, name, value_masked, value_type, source_run_item_id, source_case_id, json_path, status |
| `tool_calls` | 工具调用脱敏 trace | run_id, tool_name, level, args_masked, result_summary, ok, error_type, duration_ms, approval_id |
| `approvals` | 写操作审批 | run_id, action, target, content_hash, status(pending/approved/rejected/consumed), approved_by |
| `external_writes` | 外部写幂等 | run_id, system, content_hash, idempotency_key(unique), status, external_url |
| `changes` | PR/上传的变更 | project_id, repo, pr_number, commit_sha, base_sha, risk_level, status |
| `change_endpoints` | 变更涉及的接口 | change_id, endpoint_id, method, path, change_type |

## 新增列

| 表 | 列 | 说明 |
|---|---|---|
| projects | allowed_hosts / allowed_methods / dangerous_paths / allow_dangerous | 安全策略（缺省退回 base_url 主机；方法默认 GET/POST/PUT/PATCH；危险路径默认拦截） |
| runs | change_id / commit_sha / agent_mode / budget / degraded / summary | 绑定变更与 commit、Agent 模式与预算、降级标记 |
| run_items | verdict_evidence / rule_hits / triage_version / needs_review / manual_verdict / manual_by / manual_note | 分层归因证据、人工改判（保留自动结论） |

## 兼容性注意

- `verdict` 新增取值：`precondition_failed`、`uncertain`；旧值 `bug/case_error/env` 保留。
- blocked 运行项不再进入自动归因（已由执行层给出 `precondition_failed`）。
- `case_dependencies` 可能形成环；环内用例全部 blocked（code=dependency_cycle）。
