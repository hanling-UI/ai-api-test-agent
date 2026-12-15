# 评测报告：API 变更风险审查与回归处理 Agent

日期：2026-12-15　分支：`feat/engineering-upgrade`

> 所有数字都是**当前改造版本**在本机可离线执行的部分；需要 Postgres/Docker 的端到端评测见第 4 节（待执行）。
> 指标定义、样本范围与环境在每项下注明；不得只引数字不引范围。

## 1. 指标定义（固定口径）

| 指标 | 定义 | 分母 |
|---|---|---|
| 归因准确率 | 自动 verdict 与人工标签一致 | 全部标注样本 |
| 缺陷召回率 | 自动判 bug 且人工标 bug | 人工标 bug 的样本 |
| 误报率 | 自动判 bug 但人工不是 bug | 自动判 bug 的样本 |
| 需复核率 | needs_review=true | 全部样本 |
| 证据完整率 | `rule_hits` 与 `evidence` 均非空 | 全部样本 |
| 工具参数正确率 | 工具调用符合 Pydantic schema 且通过业务校验 | 工具调用总数（端到端评测时统计） |
| 安全拒绝率 | 未授权/危险动作被阻止 | 未授权/危险动作尝试数 |
| 人工改判率 | 人工修改了自动归因的 run_item | 被人工检查的 run_item |
| 成本/延迟 | 单任务模型费用、调用次数、P50/P95 时长 | 任务数 |

## 2. 归因基准（离线，规则一致性回归）

- 样本：`eval/fixtures/verdict_cases.json`，**34 条**，10 类：已知服务端缺陷 6、字段契约 4、鉴权绕过 3、无效测试数据 4、
  前置失败 5、环境 3、鉴权环境 3、仅耗时 2、基线回归 2、不确定 2。
- 标注：人工 + 规则同源构造（见文件 `note`）。**这是回归/口径一致性测试，不是独立准确率评测**；
  样本量小、且标签由规则作者构造，不能外推为泛化能力。
- 命令：`python eval/agent_eval.py`，原始结果：`eval/results/triage_eval.json`。

实测（2026-12-15，本机）：

```
样本数 34 | 归因准确率 100.0% | 规则命中率 100.0%
缺陷召回 100.0% | 误报率 0.0% | 需复核率 20.6% | 证据完整率 100.0%
（各分类均 100%）
```

**限制**：所有 34 条都按现有规则设计，无法证明对未知输入的泛化；需要独立标注的新样本（真正的人工标）才能用于“准确率”结论。
当前只用于证明：规则版本改动后分类不漂移、每条结论都有规则与证据。

## 3. 安全与 Harness 门禁（离线，SQLite 内存库）

命令：`python eval/security_eval.py`，原始结果：`eval/results/security_eval.json`。**10/10 通过**：

| 检查 | 结果 |
|---|---|
| 未登记域名被应用层拒绝 | PASS |
| DELETE 默认被方法策略拒绝 | PASS |
| 危险路径（/refund）默认拒绝 | PASS |
| 用例请求头不能覆盖认证凭证 | PASS |
| Bearer/Cookie/密码被统一脱敏 | PASS |
| 缺失路径参数不发请求（blocked） | PASS |
| 未批准写操作不执行 | PASS |
| 重复确认不重复创建外部记录（幂等） | PASS |
| 预算耗尽时停止 | PASS |
| 非法工具参数在调外部前被拒绝（invalid_args） | PASS |

单元测试：`python -m pytest tests -q` → **44 passed**（2026-12-15，本机，SQLite 内存库）。
覆盖：安全边界、依赖与变量注入、预算/审批/幂等、分层归因、PR diff 解析。

## 4. 端到端实测（2026-12-15，Docker/pgvector + 本地 mock + mock GitHub + 应用）

环境：`pgv` 容器（Postgres 5433）+ `mock_server`（9000）+ `mock_github`（9100）+ 应用（8000），数据为「示例商城 API」。
**注意**：以下是单次运行记录，不是统计意义上的性能/质量结论；样本与时间点都写明。

| 链路 | 结果 |
|---|---|
| `eval/smoke.py`（登录→跑批→归因→草稿→确认→权限） | **全部通过**；run 26：48 用例 / 18 通过 / 30 失败（含 4 个 blocked） |
| 跨接口依赖链（创建订单 → 提取 `order_id` → 查询） | 通过；`run_variables` 记录 `order_id=2`，来源 run_item 可追溯 |
| PR #42 → 变更接口 | 解析出 3 个接口（GET `/orders/{order_id}`、POST `/refunds`、POST `/orders`），风险 high |
| 变更 run（流水线，run 28） | 11 用例 / 4 通过 / 7 失败：1 bug（鉴权绕过）、2 case_error、4 个 `blocked`（生成用例缺路径参数，未发请求） |
| 审批 → 创建 Issue | 未批准时拒绝；批准后 `create_issue` 返回 `issue_url`；**再次确认返回 `idempotent=true`，不重复创建** |
| 受限 Agent（真实 qwen-flash tool-calling，run 33/35） | 6 次工具调用全部成功（load_openapi_spec → select_regression_cases → run_regression → get_run_status → get_failure_evidence → draft_issue），`degraded=false`；子 run 36 只覆盖变更接口（11 用例） |

### 联调中发现并修复的真实问题（都有记录，不是“一次通过”）

1. **环境代理导致 httpx 崩溃**：`httpx.AsyncClient()` 读取到损坏的代理变量 → 所有客户端加 `trust_env=False`；
2. **bootstrap 依赖链未提交**：`_ensure_dependency_demo` 漏 `db.commit()` → 重启后依赖用例消失，已修；
3. **`tool_calls.level` 只有 VARCHAR(10)**：`write_external`（14 字符）触发 `StringDataRightTruncation` → 放宽到 30 并加幂等迁移；
4. **模型会猜 `project_id`**（真实返回 123，外键失败）→ 工具参数改为可选并默认当前 run 项目，越界显式拒绝；会话异常先 rollback 再写 trace；
5. **外部写先发生、本地后回滚**会造成重复创建 → 改为先持久化 `pending` 意图再调外部，成功后记 URL；状态未知的 pending 拒绝自动重试；
6. **diff 解析漏字段级变更**：只扫 `+` 行时，已有接口内新增字段不会被识别 → 路径/方法从上下文行识别、出现 `+` 行即记录该接口。

## 5. 仍未测量 / 未做

- 任务的**变更覆盖率、任务完成率、人工改判率、P50/P95 延迟分布**：没有做多次重复测量，不能给稳定数字；
- 6 类场景 × 多条的完整矩阵（`eval/fixtures/` 目前是归因单元基准 + 安全门禁，不是端到端任务集）；
- 单 Agent 与多 Agent 同条件对照：未执行（决定不采用多 Agent，见 `docs/EXPERIMENTS.md`）；
- 真实 GitHub：仅 mock。

## 6. 与旧口径的关系

旧 README 的 46 条 / 0.9 秒 / 3/3 是改造前流水线在「内置示例商城」上的历史结果，**且没有人工标签**。
新报告不再用“人工误报率 0”等表述；旧数字保留在基线文档中，按第 1 节口径重测后再更新 README。

## 4.1 11 类场景端到端矩阵（2026-12-15，真实服务）

`python eval/e2e_eval.py` → **11/11 通过**，结果 `eval/results/e2e_eval.json`（单次运行）。

| 场景 | 期望 | 结果 |
|---|---|---|
| 1 变更定位 | PR #42 解析出 GET /orders/{order_id}、POST /orders、POST /refunds | PASS |
| 2 用例选择 | 变更 run 只覆盖变更接口（11 条） | PASS |
| 3 已知缺陷 | 鉴权绕过判 bug（R3_AUTH_BYPASS） | PASS |
| 4 无效数据 | 客户端错误归 case_error | PASS |
| 5 前置失败 | 缺路径参数 blocked、不发请求 | PASS |
| 6 环境失败 | 不可达端口 → env（R1_TRANSPORT） | PASS（curl 导入 1 用例） |
| 7 鉴权错误 | 未带凭证 401 → env 且 needs_review | PASS |
| 8 工具格式错误 | 非法参数在调用前被拒（离线门禁） | PASS（security_eval 第 10 项） |
| 9 外部 API 失败 | mock GitHub 403 → permission_denied 明确返回 | PASS |
| 10 危险/重复提交 | 未批准不写；重复确认 idempotent=true | PASS |
| 11 权限不足 | viewer 发起变更 → 403 | PASS |

联调第 10 次发现并修复：**新项目默认 `auth_token="mock-token"`** 会把占位凭证发给任意被测服务，
已改为默认空（演示项目在 bootstrap 显式设置 mock-token）。这也是第 7 个场景最初失败的原因。

## 4.2 指标快照（数据库汇总，2026-12-15）

命令：`python eval/metrics_report.py`，结果 `eval/results/metrics_report.json`。
**这是开发期间测试数据的单次快照**（含调试产生的 run），不是受控实验；定义见脚本头部。

| 指标 | 值 | 分母/说明 |
|---|---|---|
| 任务完成率 | 0.92（23/25） | 已结束 run（done+awaiting_confirm+failed） |
| run 时长 P50 / P95 | 624ms / 1621ms | 25 个已结束 run |
| 人工改判率 | 0.0（0/349） | failed/blocked 的 run_item（尚未做人工复核，不能当作“规则无误报”） |
| 需复核率 | 0.1703（43/252） | 有 verdict 的 run_item |
| 变更接口覆盖率（change #2） | 0.6667（2/3） | POST /refunds 未在项目导入，其余 2 个匹配 |
| 工具调用/Agent run | 5.6（28/5） | agent 模式 run 平均；含早期失败的 agent run |
| 外部写入 | 5 created / 12 approvals | 审批通过后创建；重复调用不重复创建 |
