# 演示步骤（5–8 分钟）

## 0. 一键启动（Windows，推荐）

前置：Docker Desktop 已启动；系统 Python 已安装依赖（fastapi/uvicorn/sqlalchemy/psycopg/httpx）。

```powershell
cd D:\项目\api-test-agent
.\run_demo.bat
```

脚本会：`docker compose up -d db`（Postgres，端口 5434，用户 postgres/postgres）→ 启动 mock(9000)、
mock GitHub(9100)、应用(8000) → 首次启动 bootstrap 自动建账号、示例项目（16 个接口）、12 条确定性用例。
**保持窗口不关**，按 Ctrl+C 停止全部服务。Agent 模式需要模型 key：脚本优先用环境变量，其次读取兄弟项目
`gpt-researcher-hybrid-retrieval\.env` 里的 `OPENAI_API_KEY`；没有 key 也能演示（Agent 会降级为流水线）。

打开 `http://127.0.0.1:8000`，账号 `tester@demo.com` / `demo1234`（管理员 `admin@demo.com` / `demo1234`，只读 `viewer@demo.com` / `demo1234`）。

如果系统禁止运行 `.ps1`（执行策略），用 `.bat` 启动即可；直接跑脚本用
`powershell -ExecutionPolicy Bypass -File .\run_demo.ps1`。

> 备选：`docker compose up -d --build` 会构建容器版应用；本次验证用的是一键脚本（本地 Python + 容器数据库）。

### 用 PyCharm 运行（等价，不用命令行脚本）

1. PyCharm 打开项目目录 `D:\项目\api-test-agent`，解释器选装了依赖的 Python（例如 `D:\software\Python3.12.10`）；
2. 在项目树里右键 **`run_demo.py` → Run**。它会自动 `docker compose up -d db`、启动 mock(9000)/mock GitHub(9100)/应用(8000)，
   命令行窗口里会打印地址；点 PyCharm 的 **Stop** 即停止这些进程（数据库容器留着，下次直接复用）。
3. 不要只右键运行根目录 `main.py`：它没有 `__main__`，也不会去启动 mock 与 mock GitHub。`mock_server/main.py`、`mock_github/main.py`
   可以单独运行（各自带 `__main__`），但完整演示还是用 `run_demo.py` 最省事。
4. 如果提示端口 8000 被占用：先 Stop 上一次运行，或检查是否有旧窗口还在跑；`Get-NetTCPConnection -LocalPort 8000` 能看到占用进程。

## 1. 演示脚本

1. **变更定位**：打开 `http://127.0.0.1:8000/changes` → 仓库 `demo/demo-store`、PR `42` → 「读取变更」→
   看到 3 个变更接口（`GET /orders/{order_id}`、`POST /orders`、`POST /refunds`）与风险等级 high。
2. **回归 + 归因**：点「流水线跑回归」→ 看到每条 run_item 的状态/verdict/规则命中/证据：
   - `[基线] 未带凭证读取订单应返回 401` → **bug**（R3_AUTH_BYPASS，鉴权绕过）；
   - `[演示] 用例问题：用户ID为0仍期望200` → **case_error**（400 被当成期望 200）；
   - `[演示] 缺少 order_id 的查询（应被 blocked）` → **precondition_failed**，`resp_status=0`，不发请求。
   - 依赖链 `[依赖链] 创建订单 → 查询刚创建的订单` 通过，`run.variables` 里 `order_id` 有来源 run_item。
3. **人工改判**：对一条失败项点「标记测试数据问题」→ `manual_verdict=case_error`，自动 verdict 保留。
4. **审批 + Issue**：对判 bug 的项点「申请提交 Issue」→ 页面展示目标与正文预览（不会自动创建）→
   「批准并提交」→ 返回 `issue_url`；再次确认返回 `idempotent=true`，不重复创建（mock GitHub 在 9100）。
5. **Agent 模式**：点「受限 Agent 跑回归」→ 观察 tool_calls 与 summary，`degraded=false` 表示模型正常；
   子 run 只覆盖变更接口（干净库 7 条）。`agent_mode=multi` 是候选多 Agent 对照，**未采用为默认**；
   实测记录见 `docs/EXPERIMENTS.md`（复跑 5 轮/模式，全部有效；completion/grounded 两者均 1.0，未观察到 grounded 收益）。
6. **安全门禁**：另开终端 `python eval/security_eval.py` → 10/10（主机 allowlist、DELETE、危险路径、
   凭证隔离、脱敏、缺参数不发请求、未批准不写、幂等、预算、非法工具参数）。
7. **评测复跑**（应用/模拟服务需在运行）：

```powershell
python eval\e2e_eval.py       # 11 类场景，实测 11/11
python eval\agent_ab.py       # 单/多 Agent 对照（需要模型 key）
python eval\metrics_report.py # 从当前数据库汇总指标（单次快照）
```

## 接真实 GitHub（可选）

默认启动的是 mock GitHub（9100），不会访问真实 GitHub。要接真实 GitHub：

1. 准备测试仓库 + PR（PR 最好改到文件名含 `openapi`/`swagger`/`api-doc`/`apispec` 的文件，并包含 `/path:` 与 `get/post` 等行）；
2. GitHub 生成 fine-grained PAT：`Pull requests: Read` + `Issues: Read and write`（建议 `Contents: Read`）；
3. 在项目 `.env` 加：
   ```
   USE_REAL_GITHUB=1
   GITHUB_API_BASE=https://api.github.com
   GITHUB_TOKEN=github_pat_xxx
   GITHUB_REPO=owner/repo
   ```
4. 运行 `run_demo.bat` / `run_demo.py`。真实模式不启动 mock GitHub，但仍启动本地被测 mock（9000）；打开 `/changes`，仓库和 PR 填你的真实仓库/PR。
5. 未点「批准并提交」不会真实写 Issue；只读测试不需要批准。撤销 PAT 即可停用。
6. 可先跑只读连通性检查：`python eval\github_live_check.py [PR号]`（不会写 Issue，也不会打印 token）。
7. 已联调结果（私有测试仓库）：PR #1 → `GET /orders/{order_id}`；变更 run 39 → bug；审批 #7 → Issue #3。详见 `docs/EVAL.md` 4.5。

注意：`GITHUB_TOKEN` 只放本机 `.env`；不要提交/发到聊天里。

## 2. 数据说明

- 默认演示数据是本地 mock（示例商城 + mock GitHub）；真实 GitHub 是可选模式，已用私有测试仓库联调（见上）；
- 新鲜数据库的 12 条用例 = 4 条人工基线 + 6 条演示用例 + 2 条依赖链用例；不依赖模型生成也能演示；
- 模型生成用例按钮需要 `OPENAI_API_KEY`（`.env` 或环境变量），失败时不影响执行/归因。
