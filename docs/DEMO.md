# 演示步骤（5–8 分钟）

前置：Docker Desktop 已启动（本改造时未运行，以下步骤需在 Docker 可用后执行）。

## 启动

```bash
cd D:\项目\api-test-agent
docker compose up -d --build          # Postgres(5434) + mock 被测服务(9000) + 应用(8000)
python -m uvicorn mock_github.main:app --port 9100   # 另开终端：本地 mock GitHub（默认 GITHUB_API_BASE）
```

打开 `http://localhost:8000`，`admin@demo.com / demo1234`，项目选「示例商城 API」。
新建/已有项目需要 `allowed_hosts` 含 `127.0.0.1`（迁移会为旧项目回填；新建项目自动填 base_url 主机）。

## 演示脚本

1. **安全边界**：打开 `/changes`，把仓库改成 `http://127.0.0.1:9000`（或直接跑一条用例指向 `evil.example.com`），
   执行/回归被拒，run item 为 `blocked`，`assert_detail.code=host_not_allowed`。对照 docs/EVAL.md 第 3 节 10 项检查。
2. **变更解析**：在 `/changes` 填 `repo=demo/demo-store, PR #42` → 读取变更 → 看到 `POST /refunds`、`GET /orders/{order_id}` 的变更接口与风险等级。
3. **回归**：点「流水线跑回归」→ 轮询 run；看每条 run_item 的状态/verdict/规则命中/证据；
   触发预埋缺陷：`POST /users` 缺 name 返回 500 → 判 bug（证据 R2_5XX + 基线）；`GET /orders/{order_id}` 不带凭证 200 → 鉴权绕过。
4. **人工改判**：对一条失败项点「标记测试数据问题」，run 详情出现 `manual_verdict=case_error`，自动 verdict 保留。
5. **前置失败**：跑依赖链（seed 自带 `[依赖链] 创建订单 → 查询刚创建的订单`）；若创建失败，下游 `blocked`、`precondition_failed`，不发请求，`run.variables` 可追溯来源。
6. **审批 + Issue**：对判 bug 的项点「申请提交 Issue」→ 页面展示目标（mock repo#runX/itemY）与正文预览 →
   「批准并提交」→ 调 `create_issue` → 返回 issue_url；重复确认返回 `idempotent=true`，不重复创建。
7. **Agent 模式**：点「受限 Agent 跑回归」→ 观察 tool_calls（load_openapi_spec / select_regression_cases /
   run_regression / get_failure_evidence / draft_issue）与 summary；模型不可用时 `degraded=true` 自动降级为流水线。

## 自动化复跑（离线）

```bash
python eval/agent_eval.py
python eval/security_eval.py
python -m pytest tests -q
```
