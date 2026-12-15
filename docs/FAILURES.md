# 失败案例与处理策略（api-test-agent）

日期：2026-12-15　分支：`feat/engineering-upgrade`

这份文档记录**实际出现了什么失败 / 我们怎么处理 / 在哪里验证**，不把计划里的模式当成已实现能力。
对应验收清单见 `docs/EVAL.md`、`docs/LIMITS.md`，原始评测结果在 `eval/results/`。

## 1. 评测场景类失败（11 类矩阵，脚本 `eval/e2e_eval.py`）

| 场景 | 实际/模拟的失败 | 系统处理 | 结果 |
|---|---|---|---|
| 未登记域名 | 用例指向 allowlist 外的 host | 应用层拒绝执行；不发送请求 | PASS（安全门禁 10/10） |
| 危险动作 | DELETE、`/refund` 等写操作 | 默认方法/危险路径策略拒绝；需显式 `allow_dangerous` | PASS |
| 缺路径参数 | `order_id` 未提供 | 不静默填 1，`blocked`，`resp_status=0`，不产生假 404 | PASS（e2e 场景 5） |
| 前置创建失败/依赖环 | 上游用例失败或依赖成环 | 下游/环内用例 blocked，不发送请求 | PASS（单元测试 + 依赖链实测） |
| 服务缺陷 | 500（期望 400/200） | 分层规则判 `bug`（R2_5XX） | PASS（e2e 场景 3） |
| 用例数据错误 | 400/422 被用例期望为 200 | 判 `case_error`，不污染 bug 报告 | PASS（e2e 场景 4） |
| 环境失败 | 连接拒绝/超时/TLS | 传输层判 `env` | PASS（e2e 场景 6） |
| 鉴权错误 | 受保护接口无凭证返回 401 | 判 `env` 且 `needs_review=true`，提示确认登录态 | PASS（e2e 场景 7） |
| 工具参数错误 | 非法/越界参数、未知工具、错误 project_id | Pydantic/作用域校验在外部调用前拒绝；写 `tool_calls` 失败 trace | PASS（security_eval 第 10 项；tools 测试） |
| 危险/重复提交 | 未批准写、重复批准 | 审批内容哈希绑定且一次性；`external_writes` 幂等，第二次返回 `idempotent=true` | PASS（e2e 场景 10） |
| 外部 API 失败 | mock GitHub 返回 403 / 404 | 分类为 `permission_denied` / `not_found` 并明确返回；不吞错 | PASS（e2e 场景 9） |
| 权限不足 | viewer 发起变更 run | 服务端 RBAC 返回 403 | PASS（e2e 场景 11） |
| 模型/LLM 不可用 | 无 key、接口报错 | 自动降级为确定性流水线，run 标记 `degraded=true` | PASS（单测 + 运行日志） |

## 2. 联调中真实发现并修复的问题

| 问题 | 根因 | 处理 | 验证 |
|---|---|---|---|
| 所有被测请求在本地执行时报 `InvalidURL: Invalid port ':1]'` | 环境里的 `NO_PROXY` 含 `[::1]`，旧版 httpx 解析失败 | 所有 httpx 客户端设 `trust_env=False` | smoke / e2e / 测试通过 |
| 启动依赖链用例后重启消失 | bootstrap 的 `_ensure_dependency_demo` 漏 `db.commit()` | 补提交；启动日志显示依赖链 3 | run 26 变量 `order_id=2` 可追溯 |
| 创建 Issue 时 500 `StringDataRightTruncation` | `tool_calls.level` 是 VARCHAR(10)，`write_external` 14 字符 | 放宽到 VARCHAR(30) 并加幂等列宽迁移 | 重新审批后成功创建、重复调用幂等 |
| 模型编造 `project_id=123` 导致外键失败 | 工具参数直接使用模型给的 id | 工具参数可省略并默认当前 run 项目；越界拒绝；异常先 rollback 再写失败 trace | 真实 tool-calling 通过 |
| 外部写已发生但本地回滚会重复创建 | 先调外部、后写本地 | 先落 `pending` 意图，再调外部；成功后写 URL；状态未知的 pending 拒绝自动重试 | 幂等测试 + e2e |
| PR diff 只扫 `+` 行，漏掉已有接口的字段级改动 | 已有 path/method 是上下文行 | 路径/方法从任意行识别，出现 `+` 行即记录该接口 | PR #42 解析出 3 个接口（含 GET /orders/{order_id}） |
| 新项目默认 `auth_token=mock-token` 会向真实服务发占位凭证 | 模型默认值 | 默认改为空；bootstrap 给演示项目显式设置 | 401 场景修复（e2e 场景 7） |
| 真实检查脚本 `python eval/github_live_check.py` 从 eval 目录运行时 `ModuleNotFoundError: app` | `sys.path` 只包含脚本目录 | 脚本开头把仓库根加入 `sys.path`，并从项目根加载 `.env` | 修复后真实 PR #1 解析出 1 个接口 |

## 3. 模型相关的失败模式与边界

- **模型可能给错参数/编造结论**：所有工具入参用 Pydantic 校验、项目作用域限制；写操作必须审批；模型总结只是解释，不改变规则 verdict。
- **模型摘要可能误述归因**（实测出现过把 `case_error` 说成 bug 的建议）：以 `verdict`/`rule_hits` 为准，人工复核可改判；这条写入限制。
- **LLM 服务故障/欠费**：首轮 A/B 时第 3 轮两种模式都遇到 DashScope `400 Access denied / overdue-payment`，自动降级为流水线并标 `degraded=true`；账户恢复后用最新代码复跑 5 轮/模式，全部有效，复跑结果见 `docs/EXPERIMENTS.md`。

## 4. 仍未验证/残余风险

- 真实 GitHub 已联调单仓库的 PR 读取与审批后创建 Issue；未覆盖真实 403/429、多仓库/组织权限、webhook / PR 评论；
- 端到端 11/11 是**单次运行**；多次运行的指标波动尚未统计；
- 34 条归因基准与规则同源，只能作为口径回归，不能证明泛化准确率；
- 跨进程重启后的状态恢复只做了"标记中断"，LangGraph 图内检查点仍是 InMemorySaver，没有完整恢复演练；
- 多 Agent 对照样本仍小（每模式 5 次、单一 PR 场景）；复跑全部有效，结论是"未观察到 grounded 收益，故不采用"，不是统计显著性结论；
- 手动上传 OpenAPI diff 入口未做（只支持 PR 解析）。
