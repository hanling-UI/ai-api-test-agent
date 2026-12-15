# AI 接口测试 Agent

> 给一个接口服务（OpenAPI / Postman / cURL 任选），自动生成测试用例、并发执行、失败归因，**人工确认后**提交缺陷。

不是聊天机器人，也不是"套了 prompt 的页面"：它真的发 HTTP 请求、真的跑断言、真的提单。

**不提供公开演示实例**（调用大模型会产生费用，公开会被刷），请按下方「快速开始」在本地一键运行：

```powershell
cd D:\项目\api-test-agent
.\run_demo.bat        # Docker 起 Postgres(5434)，本地起 mock(9000)/mock GitHub(9100)/应用(8000)，Ctrl+C 停止
# 打开 http://127.0.0.1:8000 ；变更工作台 http://127.0.0.1:8000/changes
```

演示账号：`admin@demo.com` / `tester@demo.com` / `viewer@demo.com`，密码均为 `demo1234`（首次启动自动创建）。
首次启动会自动生成示例项目（16 接口、12 条确定性用例）。完整演示步骤见 [docs/DEMO.md](docs/DEMO.md)。
想用 PyCharm 的话：右键 `run_demo.py` → Run（效果等价，点 Stop 停止）。

---

## 一、解决什么问题

| 痛点 | 现状 | 这个项目 |
|---|---|---|
| 写用例慢 | 人工编写占测试工时 40%+ | 按 6 个维度自动生成：正常 / 边界 / 异常 / 鉴权 / 幂等 / 并发 |
| 边界容易漏 | 靠人想 | Schema 驱动 + 模型补全 |
| 失败要人判断是谁的错 | 逐条翻日志 | 自动归因：**接口 bug / 用例错误 / 环境问题** |
| 缺陷单写得烂 | 缺复现步骤 | 自动生成标题 / 步骤 / 期望 / 实际 / 复现 curl |
| 写操作风险 | 自动化误触发计费或写接口 | 默认只覆盖只读接口，需显式放开 |

---

## 二、核心流程

![核心流程](docs/images/flow.png)

图反映改造后的流程：**PR/变更触发 → 变更解析（含字段级 diff）→ 绑定 commit 的变更 run → 安全执行与跨接口依赖 → 分层证据归因 → 人工复核/改判 → 缺陷草稿 → 服务端审批 → 幂等外部写入**。

## 三、架构

![架构](docs/images/architecture.png)

- 默认是**确定性流水线**（导入/变更 → 用例 → 执行 → 分层归因 → 草稿）；Agent 工具循环是可选模式（`agent_mode=agent`），候选多 Agent（`agent_mode=multi`）作为对照实验，**未采用为默认**；
- 工具层 8 个工具，全部 Pydantic 入参校验；Harness 在服务端强制主机 allowlist、方法策略、危险路径、参数校验、预算、审批（内容哈希、一次性）、外部写幂等、trace、启动恢复与脱敏；
- 详细组件职责、运行模式与安全控制点见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 四、评测（2026-12-15 实测；口径见 docs/EVAL.md）

| 检查 | 结果 |
|---|---|
| 34 条归因基准（规则一致性回归，非泛化准确率） | 归因准确率 100%、缺陷召回 100%、误报 0%、需复核率 20.6% |
| 10 项安全/Harness 门禁 | 10/10 |
| 11 类端到端（干净库） | 11/11（单次运行；变更 run 7 条，只覆盖变更接口） |
| 单元测试 | `python -m pytest tests eval/test_metrics.py -q` → 44 passed |
| 单/多 Agent 对照 | 各 3 轮；第 3 轮因 DashScope 账户问题降级；completion/grounded 两者均 0.667，**未观察到多 Agent 收益，不采用为默认** |
| 指标快照（当前 demo 库） | 14 runs；P50 491ms / P95 521ms；人工改判 0（尚未人工复核，不能当“无误报”）；变更接口覆盖 2/3 |

```bash
python eval/agent_eval.py      # 34 条归因基准（规则同源）
python eval/security_eval.py   # 安全/Harness 10 项
python eval/e2e_eval.py        # 11 类端到端（需 app/mock/mock_github/Postgres）
python eval/agent_ab.py        # 单/多 Agent 对照（需服务与模型 key）
python eval/metrics_report.py  # 数据库指标快照
```

**限制**：34 条基准与规则同源，只证明口径一致、不漂移；11/11 是单次运行；A/B 有效样本仅每模式 2 次（第 3 轮遇到模型服务欠费）。失败案例见 [docs/FAILURES.md](docs/FAILURES.md)，限制见 [docs/LIMITS.md](docs/LIMITS.md)，对照细节见 [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md)。

---

## 五、快速开始

### 方式 A：Windows 一键启动（推荐；已验证）

```powershell
cd D:\项目\api-test-agent
.\run_demo.bat
```

脚本会：`docker compose up -d db`（Postgres 5434）→ 启动 mock(9000)、mock GitHub(9100)、应用(8000)；
首次启动自动建账号、示例项目、**16 个接口 / 12 条确定性用例**（4 基线 + 6 演示 + 2 依赖链）。
打开 http://127.0.0.1:8000 或 http://127.0.0.1:8000/changes 。
也可在 PyCharm 中右键 `run_demo.py` → Run（等价，Stop 停止）。账号：admin/tester/viewer@demo.com，密码 `demo1234`。

### 方式 B：Docker 全容器（备选）

```bash
cp .env.example .env          # 填 OPENAI_API_KEY（可选；不填则生成/解释能力不可用，执行与归因仍可用）
docker compose up -d --build  # db + 被测 mock + 应用
```

### 方式 C：本地手动

```bash
python -m uvicorn mock_server.main:app --port 9000     # 被测服务
python -m uvicorn mock_github.main:app --port 9100     # mock GitHub
python -m uvicorn main:app --port 8000                 # 应用
```

> 注意启动顺序：先 mock、再应用（应用启动时会从 mock 拉 OpenAPI 生成接口/用例）；
> 环境变量见 `.env.example`；数据库默认使用 compose db（5434），可用 `DATABASE_URL` 覆盖。

### 方式 D：云上部署（Render + Neon）

1. 推送到 GitHub → Render 新建 Web Service（Runtime 选 **Docker**，Plan 选 **Free**）
2. 环境变量：

```
DATABASE_URL     postgresql+psycopg://user:pass@host/db?sslmode=require
OPENAI_API_KEY   百炼 key
OPENAI_BASE_URL  https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_FAST         qwen-flash
LLM_SMART        qwen-plus
JWT_SECRET       随机长串
DEMO_PASSWORD    demo1234
GITHUB_API_BASE  可选：默认为 mock（http://127.0.0.1:9100）；接真实 GitHub 时设为 https://api.github.com
GITHUB_TOKEN     可选：真实 token（第一版未接真实仓库）
GITHUB_REPO      可选：如 owner/repo
```

3. `start.py` 会在容器内同时拉起被测 mock（127.0.0.1:9000）与应用（$PORT），
   首次启动自动建账号、示例项目、接口与基线用例（幂等，不消耗模型额度）。

---

## 六、三种接入方式

| 服务类型 | 做法 | 备注 |
|---|---|---|
| 标准 OpenAPI | 填服务根地址 → 从服务地址导入（自动探测 `openapi.json`/`v3/api-docs`/`swagger.json`/`apispec_1.json` 等） | 最常用 |
| 无文档 / 文档被登录拦住 | 上传 spec 文件（JSON/YAML） | — |
| 手上只有一条请求 | 粘贴 cURL，或上传 Postman 集合 | 生成接口 + 立即可跑的基线用例 |
| 服务需要口令 / Cookie | 「服务有口令？」自动登录拿 Cookie，或手工设置请求头 | 覆盖 Cookie / API-Key |

导入时自动排除 `/login`、`/logout`、`/static`、`/docs`、`/openapi.json` 等**非业务接口**，避免噪声用例。

---

## 七、设计取舍

| 决策 | 理由 |
|---|---|
| 归因**规则优先**、模型只写解释 | 判定必须稳定可复现；5xx、401↔200 这类信号不应交给概率模型 |
| 400 / 422 视为等价 | 都属于"参数不合法"，框架选哪个不代表接口有缺陷 |
| 生成默认只覆盖只读接口 | 避免自动化误触发计费或写操作；需要时显式关闭 |
| 人工基线用例 + 模型生成 | 模型不保证命中已知缺陷，基线用例兜底（3 条） |
| LangGraph 只管决策流 | 中断恢复 + 提单确认 + 节点可观测；批量执行交给 asyncio |
| 前端原生 JS 无构建 | 部署简单，clone 即跑 |

---

## 八、权限模型

| 角色 | 能力 |
|---|---|
| 系统管理员 | 建项目、看全部项目、管理成员、查看审计 |
| 项目 admin | 项目内全部操作 + 成员管理 |
| tester | 导入 / 生成 / 执行 / 提单，不能管成员 |
| viewer | 只读，写操作按钮隐藏，接口层返回 403 |

前端隐藏 + 后端 `require_role` 双保险，绕过前端直接调 API 同样会被拦。

---

## 九、已知限制

- 真实 GitHub 未接（只用 mock）；真实 token / webhook / 限流未验证。
- 端到端 11/11 是单次运行；多次测量的稳定性、LLM 费用计量尚未做。
- 34 条归因基准与规则同源，不是独立人工标注；不能外推泛化准确率。
- 图内状态仍用 InMemorySaver；重启只做了运行状态的中断标记，未做完整恢复演练。
- 多 Agent 对照样本很小（每模式 3 轮、1 轮因 LLM 账户欠费降级），结论是“未观察到收益，不采用”，不是统计结论。
- 手动上传 OpenAPI diff 入口未做（仅 PR 解析）。
- 更多见 [docs/LIMITS.md](docs/LIMITS.md)、[docs/FAILURES.md](docs/FAILURES.md)。

---

## 十、目录

```
api-test-agent/
├── main.py                  FastAPI 入口（HTML 注入 build 号、静态资源禁缓存）
├── run_demo.py / .bat       Windows 一键启动（容器 Postgres + mock + mock GitHub + 应用）
├── run_demo.ps1             同上（PowerShell）
├── app/
│   ├── api.py               路由（登录/项目/用例/跑批/变更/工具轨迹/审批/统计/审计）
│   ├── graph.py             LangGraph 决策流（含 interrupt 人工确认）
│   ├── bootstrap.py         首启自举（账号/示例项目/16 接口/确定性用例/依赖链）
│   ├── models.py            表结构（含 tool_calls/approvals/external_writes/changes 等）
│   ├── migrations.py        无 Alembic：幂等 ADD COLUMN / 列宽迁移 / 回填
│   ├── fixtures.py          人工基线用例 + 演示用例
│   ├── agent/               受限 Agent（loop.py 单 Agent、multi.py 候选多 Agent）
│   ├── tools/               8 个受控工具 + Pydantic 入参
│   └── services/            parser/executor/dependency/triage_layers/harness/safety/github/...
├── mock_server/             被测服务（正常/缺陷/鉴权/500/慢响应/危险写）
├── mock_github/             本地 mock GitHub（PR/文件 diff/Issue/403/429）
├── static/                  前端（登录页 + 测试台 + /changes 变更工作台）
├── eval/                    agent_eval/security_eval/e2e_eval/agent_ab/metrics_report/...
├── docs/                    BASELINE/EVAL/FAILURES/LIMITS/SCHEMA/DEMO/ARCHITECTURE/EXPERIMENTS + images/
└── docker-compose.yml
```
