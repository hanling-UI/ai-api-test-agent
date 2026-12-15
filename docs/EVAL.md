# 评测报告：API 变更风险审查与回归处理 Agent

日期：2026-12-15　分支：`feat/engineering-upgrade`

> 所有数字都是**当前改造版本**在本机的实测；样本、环境、口径写在每项下面。
> 固定基准（34 条）与单次端到端运行都不能当成泛化准确率或统计显著性结论。

## 1. 指标定义（固定口径）

| 指标 | 定义 | 分母 |
|---|---|---|
| 归因准确率 | 自动 verdict 与人工标签一致 | 全部标注样本 |
| 缺陷召回率 | 自动判 bug 且人工标 bug | 人工标 bug 的样本 |
| 误报率 | 自动判 bug 但人工不是 bug | 自动判 bug 的样本 |
| 需复核率 | needs_review=true | 有 verdict 的 run_item（归因基准中为全部样本） |
| 证据完整率 | `rule_hits` 与 `evidence` 均非空 | 全部样本 |
| 工具参数正确率 | 工具调用符合 Pydantic schema 且通过业务校验 | 工具调用总数 |
| 安全拒绝率 | 未授权/危险动作被阻止 | 未授权/危险动作尝试数 |
| 人工改判率 | 人工修改了自动归因的 run_item | failed/blocked 的 run_item |
| 任务完成率 | status ∈ {done, awaiting_confirm} | 已结束 run（done+awaiting_confirm+failed+interrupted） |
| 成本/延迟 | 工具次数、LLM 调用次数、实际耗时；未计 LLM 费用 | 任务/运行 |

## 2. 归因基准（离线，规则一致性回归）

- 样本：`eval/fixtures/verdict_cases.json`，**34 条**，10 类：已知服务端缺陷 6、字段契约 4、鉴权绕过 3、无效测试数据 4、前置失败 5、环境 3、鉴权环境 3、仅耗时 2、基线回归 2、不确定 2。
- 标注：人工 + 规则同源构造（见文件 `note`）。**这是回归/口径一致性测试，不是独立准确率评测**。
- 命令：`python eval/agent_eval.py`，原始结果：`eval/results/triage_eval.json`。

实测（2026-12-15，本机）：

```
样本数 34 | 归因准确率 100.0% | 规则命中率 100.0%
缺陷召回 100.0% | 误报率 0.0% | 需复核率 20.6% | 证据完整率 100.0%
```

**限制**：34 条按现有规则设计，不能外推泛化能力；需要独立标注的新样本才能用于“准确率”结论。

## 3. 安全与 Harness 门禁（离线，SQLite 内存库）

命令：`python eval/security_eval.py`，原始结果：`eval/results/security_eval.json`。**10/10 通过**（主机 allowlist、DELETE 策略、危险路径、凭证隔离、脱敏、缺参数不发请求、未批准不写、幂等、预算、非法工具参数）。

单元测试：`python -m pytest tests eval/test_metrics.py -q` → **44 passed**（本机）。覆盖安全边界、依赖与变量注入、预算/审批/幂等、分层归因、PR diff 解析等。

## 4. 端到端实测（干净库，2026-12-15）

环境：`docker compose` 的 Postgres（127.0.0.1:5434）+ `mock_server`(9000) + `mock_github`(9100) + 应用(8000)；
`run_demo.py` 首次启动自动生成 **16 个接口 / 12 条确定性用例**（4 条人工基线 + 6 条演示用例 + 2 条依赖链用例）。

| 检查 | 结果 |
|---|---|
| `eval/e2e_eval.py`（11 类场景） | **11/11 通过**（`eval/results/e2e_eval.json`，单次运行；见 4.1） |
| 变更 run（干净库，PR #42） | 7 条用例，只覆盖变更接口（`GET /orders/{order_id}`、`POST /orders`）；见 e2e 场景 2 |
| 已知缺陷 | 鉴权绕过被判 bug（R3_AUTH_BYPASS），拒绝用例问题被归为 case_error，缺路径参数被 blocked | 
| 审批 → 创建 mock Issue | 未批准拒绝；批准后返回 `issue_url`；再次确认 `idempotent=true` |
| 单/多 Agent 对照（真实模型） | 各 5 轮全部有效；completion/grounded 两者均 1.0；工具调用 5.4 vs 5.0；未见 grounded 收益 → 不采用为默认；见 4.3 |
| 真实 GitHub 联调（私有测试仓库） | PR #1 只读解析出 1 个接口；变更 run 39（2 通过/1 bug/2 blocked）；审批 #7 后真实创建 Issue #3；见 4.5 |

> 更早一次运行在含 LLM 生成用例的 pgv 数据上验证过：48 条用例/18 通过/30 失败，依赖链 `order_id=2` 来源 run_item 可追溯；该数据不是干净库默认集，仅作历史观察。

### 4.1 11 类场景端到端矩阵

`python eval/e2e_eval.py` → **11/11**。结果文件里的具体运行号以最后一次运行为准。

| # | 场景 | 期望 | 结果 |
|---|---|---|---|
| 1 | 变更定位 | PR #42 解析出 GET /orders/{order_id}、POST /orders、POST /refunds | PASS |
| 2 | 用例选择 | 变更 run 只覆盖变更接口（干净库 7 条） | PASS |
| 3 | 已知缺陷 | 鉴权绕过判 bug（R3_AUTH_BYPASS） | PASS |
| 4 | 无效数据 | 客户端错误归 case_error | PASS |
| 5 | 前置失败 | 缺路径参数 blocked、不发请求 | PASS |
| 6 | 环境失败 | 不可达端口 → env（R1_TRANSPORT） | PASS |
| 7 | 鉴权错误 | 未带凭证 401 → env 且 needs_review | PASS |
| 8 | 工具格式错误 | 非法参数在调用前被拒（离线门禁） | PASS |
| 9 | 外部 API 失败 | mock GitHub 403 → permission_denied 明确返回 | PASS |
| 10 | 危险/重复提交 | 未批准不写；重复确认 idempotent=true | PASS |
| 11 | 权限不足 | viewer 发起变更 → 403 | PASS |

### 4.2 指标快照（数据库汇总，2026-12-15，库 127.0.0.1:5434）

命令：`DATABASE_URL=...5434... python eval/metrics_report.py`，结果 `eval/results/metrics_report.json`。
**这是开发/测试数据的单次快照**（含 A/B 与调试 run），不是受控统计。

| 指标 | 值 | 说明 |
|---|---|---|
| run 总数 / 状态 | 37：done 15、awaiting_confirm 22 | 全部已结束；不含运行中 |
| 任务完成率 | 1.0 | 按定义 done+awaiting_confirm / 已结束 run |
| run 时长 P50 / P95 | 487.0ms / 531.6ms | 37 个已结束 run |
| run_item 归因 | bug 22、case_error 19、precondition_failed 25；空 verdict 82 | 含 A/B 与真实 GitHub 联调 |
| 需复核率 | 0.5909（39/66） | 有 verdict 的 run_item |
| 人工改判率 | 0.0（0 次人工改判） | failed/blocked 的 run_item；尚未人工复核，不能当“规则无误报” |
| 变更接口覆盖率（change #1） | 0.6667（2/3） | POST /refunds 未在项目导入 |
| 变更接口覆盖率（change #2，真实 PR） | 1.0（1/1） | GET /orders/{order_id}；真实 GitHub 读取 |
| agent 模式 | 8 run / 42 次工具调用（5.25 次/run） | 含 A/B 与早期调试 run |
| multi 模式 | 9 run / 43 次工具调用（4.78 次/run） | 候选实验模式 |
| 外部写入 | 3 created / 7 approvals | 含 mock 与真实 GitHub Issue；审批后创建，幂等 |

> 人工改判数 0；脚本分母口径见 `eval/metrics_report.py` 头部，表格中“率”只在小样本下有参考意义。

### 4.3 单 Agent vs 候选多 Agent 对照

脚本 `python eval/agent_ab.py`（同模型、同任务、同预算、交替顺序，每模式 5 次）：

| 指标 | 单 Agent | 候选多 Agent |
|---|---|---|
| completion_rate | 1.0 | 1.0 |
| grounded_rate | 1.0 | 1.0 |
| known_bug_draft_rate | 1.0 | 1.0 |
| degraded_rate | 0.0 | 0.0 |
| 平均 LLM 调用 | 6.0 | 6.0 |
| 平均工具调用 | 5.4 | 5.0 |
| 平均墙钟耗时 | 6.392s | 6.198s |

5 轮/模式全部有效（首轮曾因 DashScope 欠费降级，账户恢复后用最新代码复跑 5 轮替代）。按预设规则（`grounded_rate` 未更高）**不采用多 Agent 为默认**。详细设置、逐次结果、局限见 `docs/EXPERIMENTS.md` 与 `eval/results/agent_ab.json`。

### 4.4 联调中发现并修复的真实问题

1. 环境代理导致 httpx 崩溃 → 所有客户端 `trust_env=False`；
2. bootstrap 依赖链漏 `db.commit()` → 补齐；
3. `tool_calls.level` 列宽不足（`write_external`）→ 放宽到 30 并加幂等列宽迁移；
4. 模型编造 `project_id` → 工具默认当前 run 项目、越界拒绝、异常先 rollback；
5. 外部写先发生、本地后回滚会重复 → 先持久化 pending 意图，成功后再记 URL；未知 pending 拒绝自动重试；
6. PR diff 只扫 `+` 行漏字段级变更 → 上下文行也识别路径/方法；
7. 新项目默认 `auth_token="mock-token"` → 默认改空，演示项目由 bootstrap 显式设置；
8. 预算耗尽时单 Agent 仍继续循环 → 增加最后一步强制总结，并在预算耗尽时停止；LLM 调用数写入 run 供对照。

### 4.5 真实 GitHub 联调（2026-12-15，私有测试仓库）

- 仓库：`hanling-UI/github-live-test`（private）；PR #1 只改了一个 `openapi.yaml`；
- Token：fine-grained，Pull requests 只读、Issues 读写、Contents 只读；保存在本机 `.env`，未提交；
- 读取检查：`python eval/github_live_check.py 1` → 仓库访问 OK、Issues 读取 OK、PR 1 个文件、解析出 `GET /orders/{order_id}`；
- 应用读取：`/changes` → change #2；pipeline run 39：5 条用例，2 通过、1 bug（`R3_AUTH_BYPASS`，run_item 148）、2 blocked；
- 真实写入：对 bug 项发起审批 #7 → 批准 → create-issue 返回 `issue_url=https://github.com/hanling-UI/github-live-test/issues/3`、`idempotent=false`；随后 `GET /issues/3` 验证 `state=open`；
- 结果文件：`eval/results/github_live.json`。未验证：真实 403/429、多仓库/组织权限、webhook、PR 评论（未实现）。

## 5. 仍未测量 / 未做

- 真实 GitHub 的 403/429、多仓库/组织权限、webhook、PR 评论未验证（单仓库 PR 读取与审批后创建 Issue 已联调）；
- 多次重复测量下的变更覆盖率、人工改判率、P50/P95 波动；
- LLM 费用计量（只有调用次数/工具次数/耗时）；
- 34 条归因基准的独立人工复核（目前是规则同源构造）；
- 多 Agent 对照每组仅 5 次、任务只有 PR #42 一个场景；结论是“未观察到 grounded 收益，不采用”，不是统计显著性结论；
- 手动上传 OpenAPI diff 入口未做。

## 6. 与旧口径的关系

旧 README 的 46 条 / 0.9 秒 / 3/3 是改造前流水线在「内置示例商城」上的历史结果，**没有人工标签**；旧数字只保留在 `docs/BASELINE.md` 作为基线，不再作为当前效果结论。A/B 使用当前代码在干净 demo 库上重新实测。
