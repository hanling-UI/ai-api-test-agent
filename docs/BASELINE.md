# 改造前基线（BEFORE）

日期：2026-12-15
分支保护记录：改造前的未提交改动已提交到 `wip/pre-upgrade-20261215`，改造在 `feat/engineering-upgrade` 上进行。

## 1. 仓库状态

| 项 | 值 |
|---|---|
| 仓库 | `D:\项目\api-test-agent` |
| 改造前 main HEAD | `8e1a197` |
| 保护分支 commit | `763c851`（wip: 保护改造前现有改动（2026-12-15）） |
| 改造分支 | `feat/engineering-upgrade` |
| 未提交改动 | 0（已在保护分支保存） |

保护分支包含的既有改动：README、app/api.py、eval/make_doc_project.py、eval/make_resumes.py、
eval/metrics.py、eval/petstore_bench.py、static/app.js、static/app.v3.js，以及新增的
eval/make_diagrams.py、eval/make_tracker.py、eval/test_metrics.py。

## 2. 运行环境

| 项 | 值 |
|---|---|
| Python | 3.12.10（`D:\software\Python3.12.10`） |
| fastapi | 0.162.2 |
| sqlalchemy | 2.1.8 |
| pytest | 9.2.0 |
| Docker | **本次基线时 Docker Desktop 未运行**（`docker ps` 连接 npipe 失败）→ Postgres 相关集成测试未能在基线时重跑 |
| 数据库 | 默认 `postgresql+psycopg://postgres:postgres@127.0.0.1:5433/postgres`（pgv 容器） |

## 3. 基线测试结果（本次实际执行）

```
python -m pytest eval/test_metrics.py -q
=> 4 passed

python -m pytest tests/test_hybrid_retrieval.py -q   (副项目)
=> 12 passed
```

## 4. 现有对外宣称（来自 README，改造前状态，需按新口径重测）

| 项目 | 用例数 | 通过 | 失败 | 已知缺陷检出 | 人工误报率 | 说明 |
|---|---|---|---|---|---|---|
| 内置示例商城（预埋 3 缺陷） | 46 | 23 | 23 | 3/3 | 未记录 | 三个预埋缺陷均被规则判为 bug；未保存逐条人工标签 |
| gpt-researcher（22 接口） | 41 | 11 | 30 | 0 | 未记录 | 失败均为 404（虚构 ID），未观察服务端缺陷 |

**基线口径注意**：以上数字没有人工标签，不能计算“误报率”；新评测必须建立带标签的固定基准。

## 5. 改造前已知缺陷（本计划的直接输入）

1. `app/services/executor.py::_fill_path` 把缺失路径参数静默填 `1`，制造假 404 与错误归因；
2. 无项目级域名 allowlist，接口导入后即可打任意 URL；
3. 无请求方法/危险动作策略；
4. 无脱敏实现（`resp_body`、trace、日志都会留存原始 Authorization/Cookie）；
5. 归因仅基于 HTTP 状态码的 5 条规则，无“前置失败 / 不确定 / 历史基线”分层；
6. 无工具 schema 校验、调用预算、审批记录、幂等表；
7. `InMemorySaver` 使状态只在进程内，重启丢失；
8. `eval/metrics.py` 只做分布统计，缺少固定基准集与人工标签。

## 6. 复现命令

```bash
cd D:\项目\api-test-agent
python -m pytest eval/test_metrics.py -q
# 需要 Docker/Postgres 启动后：
docker compose up -d --build
python eval/smoke.py
python eval/metrics.py
```

## 7. 本次基线未能执行的项目

- `eval/smoke.py`、`eval/metrics.py`、`eval/petstore_bench.py`：依赖本地 Postgres（Docker 未启动）。
- 这些脚本在 Docker 启动后需要重跑并记录原始输出；在未记录前，不将任何新数字写入 README/简历。
