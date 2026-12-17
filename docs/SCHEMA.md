# 数据模型

数据库为 PostgreSQL，ORM 使用 SQLAlchemy。每张表包含自增主键 `id`，下表中不再重复列出；时间字段使用带时区的 UTC 时间；JSON 字段保存请求、断言、策略或证据等结构化数据。

## 用户与权限

### users

| 列 | 类型 | 说明 |
|---|---|---|
| email | String(120) | 登录邮箱，唯一 |
| name | String(80) | 用户名 |
| password_hash | String(200) | 密码哈希 |
| is_system_admin | Boolean | 是否系统管理员 |
| avatar | Text | 头像地址 |
| created_at | DateTime | 创建时间 |

### projects

| 列 | 类型 | 说明 |
|---|---|---|
| name | String(120) | 项目名称 |
| base_url | String(300) | 被测服务根地址 |
| env | String(20) | 环境标识，如 test、prod |
| auth_token | String(200) | 服务认证 Token |
| custom_headers | JSON | 自定义请求头 |
| allowed_hosts | JSON | 主机 allowlist |
| allowed_methods | JSON | 允许的 HTTP 方法 |
| dangerous_paths | JSON | 危险路径规则 |
| allow_dangerous | Boolean | 是否允许危险动作 |
| owner_id | Integer | 所有者，关联 users.id |
| created_at | DateTime | 创建时间 |

### project_members

| 列 | 类型 | 说明 |
|---|---|---|
| project_id | Integer | 项目，关联 projects.id |
| user_id | Integer | 用户，关联 users.id |
| role | String(20) | 项目角色：admin、tester、viewer |

`project_id` 与 `user_id` 组合唯一。

## 接口与用例

### endpoints

| 列 | 类型 | 说明 |
|---|---|---|
| project_id | Integer | 所属项目，关联 projects.id |
| method | String(10) | HTTP 方法 |
| path | String(300) | 接口路径 |
| summary | String(300) | 接口摘要 |
| params | JSON | 参数定义 |
| body_schema | JSON | 请求体 Schema |
| response_schema | JSON | 响应体 Schema |
| auth_type | String(30) | 鉴权类型 |

### cases

| 列 | 类型 | 说明 |
|---|---|---|
| endpoint_id | Integer | 所属接口，关联 endpoints.id |
| name | String(200) | 用例名称 |
| dimension | String(20) | 用例维度 |
| request | JSON | 请求定义 |
| expect | JSON | 断言与期望 |
| enabled | Boolean | 是否启用 |
| source | String(20) | 用例来源 |
| fingerprint | String(80) | 用例去重指纹 |

### case_dependencies

| 列 | 类型 | 说明 |
|---|---|---|
| case_id | Integer | 依赖方用例，关联 cases.id |
| source_case_id | Integer | 被依赖用例，关联 cases.id |
| var_name | String(80) | 变量名 |
| json_path | String(200) | 从被依赖响应中提取值的 JSONPath |

## 接口变更

### changes

| 列 | 类型 | 说明 |
|---|---|---|
| project_id | Integer | 所属项目，关联 projects.id |
| source | String(20) | 变更来源，如 github、upload |
| repo | String(160) | 仓库 |
| pr_number | Integer | PR 编号 |
| commit_sha | String(80) | 当前 commit |
| base_sha | String(80) | 基线 commit |
| title | String(300) | 标题 |
| summary | Text | 摘要 |
| risk_level | String(20) | 风险等级 |
| status | String(20) | 处理状态 |
| created_by | Integer | 创建人，关联 users.id |
| created_at | DateTime | 创建时间 |

### change_endpoints

| 列 | 类型 | 说明 |
|---|---|---|
| change_id | Integer | 所属变更，关联 changes.id |
| endpoint_id | Integer | 对应接口，可为空 |
| method | String(10) | HTTP 方法 |
| path | String(300) | 接口路径 |
| change_type | String(20) | added、modified、removed、ambiguous |
| diff_summary | Text | diff 摘要 |

## 运行与归因

### runs

| 列 | 类型 | 说明 |
|---|---|---|
| project_id | Integer | 所属项目，关联 projects.id |
| status | String(30) | 运行状态 |
| total | Integer | 用例总数 |
| passed | Integer | 通过数 |
| failed | Integer | 失败数 |
| duration_ms | Integer | 总耗时 |
| created_by | Integer | 创建人，关联 users.id |
| change_id | Integer | 关联的变更，可为空 |
| commit_sha | String(80) | 绑定的 commit |
| agent_mode | String(20) | pipeline、agent、multi 或工具子任务 tool |
| budget | JSON | 运行预算与用量 |
| degraded | Boolean | 是否发生模型降级 |
| llm_calls | Integer | 模型调用次数 |
| summary | Text | 运行摘要 |
| started_at | DateTime | 开始时间 |
| finished_at | DateTime | 结束时间，可为空 |

### regression_links

| 列 | 类型 | 说明 |
|---|---|---|
| parent_id | Integer | 主键，关联 runs.id，限制每个 Agent 父任务只能登记一次回归 |
| child_id | Integer | 唯一，关联 runs.id，用于复用结果和读取证据 |

### run_items

| 列 | 类型 | 说明 |
|---|---|---|
| run_id | Integer | 所属运行，关联 runs.id |
| case_id | Integer | 所属用例，关联 cases.id |
| status | String(20) | 运行状态 |
| request | JSON | 实际请求 |
| resp_status | Integer | HTTP 响应状态码 |
| resp_body | Text | 响应正文 |
| elapsed_ms | Integer | 耗时 |
| assert_detail | JSON | 断言详情 |
| verdict | String(20) | 自动归因结论 |
| verdict_reason | Text | 归因说明 |
| verdict_evidence | JSON | 证据链 |
| rule_hits | JSON | 命中的规则 |
| triage_version | String(20) | 归因规则版本 |
| needs_review | Boolean | 是否需要人工复核 |
| manual_verdict | String(20) | 人工结论 |
| manual_by | Integer | 人工判定人，关联 users.id |
| manual_note | Text | 人工备注 |

`verdict` 的取值包括 `bug`、`case_error`、`env`、`precondition_failed` 和 `uncertain`。

### run_variables

| 列 | 类型 | 说明 |
|---|---|---|
| run_id | Integer | 所属运行，关联 runs.id |
| name | String(80) | 变量名 |
| value_masked | String(400) | 脱敏后的变量值 |
| value_type | String(20) | 变量类型 |
| source_run_item_id | Integer | 来源运行项 |
| source_case_id | Integer | 来源用例 |
| json_path | String(200) | 来源字段 |
| status | String(20) | resolved、missing、blocked |

## 工具、审批与外部写入

### tool_calls

| 列 | 类型 | 说明 |
|---|---|---|
| run_id | Integer | 所属运行，关联 runs.id |
| tool_name | String(80) | 工具名称 |
| level | String(30) | read、execute、write_draft、write_external |
| args_masked | JSON | 脱敏后的入参 |
| result_summary | Text | 结果摘要 |
| ok | Boolean | 是否成功 |
| error_type | String(40) | 错误类型 |
| duration_ms | Integer | 耗时 |
| approval_id | Integer | 关联审批，可为空 |
| created_at | DateTime | 创建时间 |

### approvals

| 列 | 类型 | 说明 |
|---|---|---|
| run_id | Integer | 所属运行，关联 runs.id |
| action | String(40) | 操作类型 |
| target | String(300) | 目标对象 |
| content_hash | String(80) | 目标内容哈希 |
| status | String(20) | pending、approved、rejected、consumed |
| approved_by | Integer | 审批人，关联 users.id |
| approved_at | DateTime | 审批时间 |
| created_at | DateTime | 创建时间 |

### external_writes

| 列 | 类型 | 说明 |
|---|---|---|
| run_id | Integer | 所属运行，关联 runs.id |
| system | String(30) | 外部系统，如 github |
| kind | String(30) | 写入类型，如 issue |
| target | String(300) | 目标对象 |
| content_hash | String(80) | 内容哈希 |
| idempotency_key | String(120) | 幂等键，唯一 |
| status | String(20) | created、failed |
| external_url | String(400) | 外部结果地址 |
| created_at | DateTime | 创建时间 |

`run_id`、`system` 和 `content_hash` 组合唯一。

### issues

| 列 | 类型 | 说明 |
|---|---|---|
| project_id | Integer | 所属项目，关联 projects.id |
| endpoint_id | Integer | 对应接口，关联 endpoints.id |
| run_id | Integer | 来源运行，关联 runs.id |
| run_item_id | Integer | 来源运行项，关联 run_items.id |
| title | String(300) | 标题 |
| severity | String(20) | 严重级别 |
| steps | Text | 复现步骤 |
| expected | Text | 期望结果 |
| actual | Text | 实际结果 |
| curl | Text | 复现请求 |
| status | String(20) | draft 或 submitted |
| created_by | Integer | 创建人，关联 users.id |
| created_at | DateTime | 创建时间 |

### audit_logs

| 列 | 类型 | 说明 |
|---|---|---|
| actor_id | Integer | 操作人，关联 users.id |
| action | String(50) | 操作 |
| target | String(200) | 目标 |
| detail | Text | 操作详情 |
| created_at | DateTime | 创建时间 |

## 主要关系

- 一个用户拥有多个项目，并通过 `project_members` 以项目角色参与其他项目。
- 一个项目包含多个接口、变更、运行和缺陷；一个接口包含多个用例。
- 一个用例可以依赖另一个用例的响应字段，依赖关系记录在 `case_dependencies`。
- 一个变更对应多个受影响接口，记录在 `change_endpoints`；`runs.change_id` 将运行绑定到变更。
- 一次运行包含多个运行项、变量、工具调用、审批和外部写入记录。
- 缺陷关联项目、接口、运行、运行项和创建人；审计日志记录关键操作。
