# 演示路径与完整 Trace

本文记录两条路径：第一条只依赖本地 mock 服务，可在 README 的启动步骤后复现；第二条是真实 GitHub 测试仓库的实测 trace（被测 API 是本地受控服务）。

## 一、本地可复现演示（无需 GitHub token）

1. 按 README 启动演示环境：Windows 运行 `run_demo.bat`，或运行 `python run_demo.py`。启动 PostgreSQL、mock 被测服务、mock GitHub 和应用后，打开 <http://127.0.0.1:8000>，用 `admin@demo.com / demo1234` 或 `tester@demo.com / demo1234` 登录。
2. 打开变更工作台 <http://127.0.0.1:8000/changes>，选择演示项目，保持仓库 `demo/demo-store`、PR `42`，点击「读取变更」。
3. 在「回归任务」点击「流水线跑回归」或「受限 Agent 跑回归」。`demo/demo-store#42` 的 mock OpenAPI patch 修改 `GET /orders/{order_id}` 的定义，并新增 `/refunds`、`/orders`；只有项目已导入的接口会映射成回归范围。
4. 在「失败详情 / 证据 / 人工操作」查看失败项、`verdict`、规则命中和证据；对判为 bug 的项点击「申请提交 Issue」。页面会先展示审批预览和内容哈希，不会自动创建 Issue。
5. 点击「批准并提交」后，工作台才调用外写；同一审批或相同内容的重复提交不会重复创建 Issue。mock GitHub 的 Issue 保存在进程内存中，重启会清空。
6. 在第 5 节「变量、工具调用与审批 trace」查看审批记录和调用结果；也可以用页面上的「已有 run ID」或 `/changes?run=<run_id>` 重新加载同一条 run。

这条路径用于复现产品流程。真实 GitHub 测试仓库的证据见下一节。

## 二、真实 GitHub 测试仓库：run 44 完整 Trace

| 阶段 | 实际记录 |
|---|---|
| PR | `hanling-UI/github-live-test` PR [#1](https://github.com/hanling-UI/github-live-test/pull/1)，文件 `openapi.yaml` 新增 `GET /orders/{order_id}`；commit `70d3d95b5c00f996d9f8b47089c33780bbee56f6` |
| 变更映射 | change #2 映射接口 id 16：`GET /orders/{order_id}`；PR #1 改动 1 个接口 |
| 回归 | run #44，`pipeline` 模式，5 项：2 passed / 3 failed；耗时 481 ms |
| 失败归因 | item #194 `[基线] 未带凭证读取订单应返回 401`：期望 401、实际 200，`verdict=bug`，rule `R3_AUTH_BYPASS`（同时命中历史基线 `B2_PREEXISTING`）。item #191/#192 为 `blocked / precondition_failed`（前置用例缺失 / 缺少路径参数），不是接口缺陷 |
| 审批前 | run #44 `awaiting_confirm`；GitHub open Issue 仍为 2 个（#2、#3）；审批 #10 为 `pending`，target=`hanling-UI/github-live-test#run44/item194`，content_hash=`1ccdb584f6d2a0201c891fae384ed880428c83d9` |
| 第一次批准 | 审批 #10 批准并按 hash 重算后消费；`create_issue` 返回 Issue [#4](https://github.com/hanling-UI/github-live-test/issues/4)，`idempotent=false`；Issue 数 2→3 |
| 重复审批 | 审批 #11（相同 target/content_hash）批准后再次 `create_issue`，返回同一 Issue #4，`idempotent=true`；trace 中两个审批记录均为 `consumed` |
| 最终状态 | trace 记录 2 次 `create_issue`（1 次新建、1 次幂等命中）；run #44 的详情状态仍为 `awaiting_confirm`，没有因为创建 Issue 自动关闭 |

公开可核对的原件是上面的 PR 与 Issue；完整本地 JSON 证据保留在验收证据包中（run 44 trace、审批请求、Issue 列表前后对比）。本次验证的**被测 API 是 `http://127.0.0.1:9000` 的本地受控服务**，不是公司生产系统，也不是客户试点。

## 三、实际支持的失败处理边界

- 执行器对单个 HTTP 请求使用 10 秒超时；GitHub API 请求 8 秒；项目登录请求 15 秒。单个用例的超时或异常会被记录，不会让整批用例消失。
- 当前执行器**没有**自动重试分支，也没有可跨进程恢复的持久化执行检查点。`graph.py` 里的 `InMemorySaver` 只在同一进程内保存 LangGraph 状态，不能当作进程重启后的断点续跑。
- 模型/Agent 循环异常时会降级到确定性流水线；图的执行异常也会回退到流水线。服务启动时会把超过 900 秒仍停在 `running` 的旧 run 标为 `interrupted`，但不会自动继续执行。
- 因此本仓库能够说明的是「超时隔离、失败隔离、模型异常降级、启动时 interrupted 状态修复」；不能声称已实现自动重试或持久化断点恢复。
