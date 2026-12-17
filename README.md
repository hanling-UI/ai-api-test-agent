# 变更驱动的 API 回归测试 Agent

一个 PR 如果只改了共享字段，单看补丁可能找不到受影响的接口。这个项目按提交 SHA 对比两版 OpenAPI，追踪同一文件中的引用，按 HTTP 方法和路径选取回归用例。上游依赖失败时阻断后续请求，避免把前置条件问题报成接口缺陷。

默认使用确定性流水线。开启 Agent 模式后，模型通过 Function Calling 选择工具，服务端根据完整回归结果判断能否起草缺陷单。对话上下文只接收脱敏结果或结构化摘要，长证据可以按运行项 ID 查询或分页读取。向 GitHub 写入 Issue 仍需人工审批。

## 可复现的结果

| 验证方式 | 观察结果 |
|---|---|
| 9 组本地 OpenAPI 对照 | 按场景累计 9 个受影响接口，漏选从 8 个降至 0 个，误选从 3 个降至 0 个 |
| 24 组模拟工具响应 | JSON 解析失败从 10 次降至 0 次，草稿权限误判从 5 次降至 0 次 |
| 15 类场景各运行 3 次 | 本地研究服务的 11 类负向场景、4 类故障注入共 45 次，归因和草稿决策均符合预期 |
| [GitHub 测试仓库演示](docs/DEMO.md) | 本地订单接口未带凭证时实际返回 200，预期为 401。两次审批同一内容，仅创建 [Issue #4](https://github.com/hanling-UI/github-live-test/issues/4) |

前两项可用 `python -m eval.reliability` 离线复现。后两项来自已完成的场景验收和测试仓库联调。详见[评测方法和边界](docs/EVALUATION.md)。

## 功能

- **变更范围回归**：按提交 SHA 对比两版 OpenAPI，追踪同文件内共享定义的引用。缺少快照时展示补丁推断及复核原因。
- **接口接入**：支持从 OpenAPI、Postman 集合或 cURL 导入接口，并自动生成基线用例。
- **安全执行**：主机 allowlist、方法策略、危险路径拦截、显式依赖 DAG、参数来源校验、凭证隔离和统一脱敏。
- **失败归因**：按传输、前置条件、HTTP 断言、历史基线和不确定五个层次给出证据，保留规则命中与自动结论。
- **人工复核**：支持改判、审批缺陷草稿和查看完整审计记录。
- **受控外部写入**：审批绑定目标与内容哈希，一次性消费；外部写操作使用幂等键防止重复提交。
- **可选 Agent 模式**：通过 OpenAI 兼容接口调用模型，工具调用受服务端 allowlist 和范围限制；模型超时时查询已持久化的回归记录，复用完成结果。状态不明时暂停复核。
- **Web 工作台**：提供测试台和 `/changes` 变更工作台，支持实时进度、失败证据、审批和工具 trace。

## 架构

![系统架构](docs/diagrams/architecture.png)

![端到端流程](docs/diagrams/flow.png)

组件职责见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)，数据模型见 [docs/SCHEMA.md](docs/SCHEMA.md)。

## 快速开始

前置条件：Python 3.12 和 Docker。

```powershell
git clone https://github.com/hanling-UI/ai-api-test-agent.git
cd ai-api-test-agent
python -m pip install -r requirements.txt
Copy-Item .env.example .env
.\run_demo.bat
```

`run_demo.bat` 会启动 PostgreSQL、被测 mock 服务、mock GitHub 和应用。打开 `http://127.0.0.1:8000`，变更工作台位于 `http://127.0.0.1:8000/changes`。首次启动会自动创建演示项目、示例接口和用例。

演示账号：

| 账号 | 密码 | 角色 |
|---|---|---|
| `admin@demo.com` | `demo1234` | 管理员 |
| `tester@demo.com` | `demo1234` | 测试人员 |
| `viewer@demo.com` | `demo1234` | 只读用户 |

也可以运行 `python run_demo.py`，或在 PyCharm 中直接运行该文件。

Docker Compose 启动方式：

```powershell
Copy-Item .env.example .env
docker compose up -d --build
```

## 配置

常用环境变量见 `.env.example`：

| 变量 | 说明 |
|---|---|
| `DATABASE_URL` | PostgreSQL 连接串 |
| `JWT_SECRET` | JWT 签名密钥 |
| `TARGET_BASE_URL` | 被测服务根地址 |
| `OPENAI_API_KEY` | OpenAI 兼容模型密钥，可选 |
| `OPENAI_BASE_URL` | 模型服务地址 |
| `LLM_FAST`、`LLM_SMART` | 模型名称 |
| `DEMO_PASSWORD` | 演示账号密码 |
| `USE_REAL_GITHUB` | 设为 `1` 时使用真实 GitHub |
| `GITHUB_API_BASE` | GitHub API 地址 |
| `GITHUB_TOKEN` | GitHub 访问令牌 |
| `GITHUB_REPO` | GitHub 仓库，格式为 `owner/repo` |

密钥和令牌只放在本地 `.env` 中，不要提交到仓库。

## 使用

1. 登录工作台，选择或创建项目并导入接口。
2. 在测试台运行用例，查看运行状态、失败证据和归因结果。
3. 在 `/changes` 中输入仓库和 PR 号，读取变更并执行绑定 commit 的回归。
4. 对需要人工判断的结果进行改判，或生成缺陷草稿。
5. 审批后提交外写，创建 GitHub Issue。

## GitHub 集成

默认使用本地 mock GitHub。需要访问真实 GitHub 时，在 `.env` 中配置：

```dotenv
USE_REAL_GITHUB=1
GITHUB_API_BASE=https://api.github.com
GITHUB_TOKEN=
GITHUB_REPO=owner/repo
```

读取 PR 和提交对应的规范文件分别需 Pull requests 和 Contents 读取权限。只有创建 Issue 才需 Issues 写权限。读取 PR 变更时，解析器会检查文件名包含 `openapi`、`swagger`、`api-doc` 或 `apispec` 的文件，并从中识别变更的路径和方法。Issue 创建必须先经过服务端审批；当前版本不包含 webhook 和 PR 评论自动回写。

## 接口接入

| 场景 | 接入方式 |
|---|---|
| 服务提供 OpenAPI 文档 | 填写服务根地址，从地址导入，自动探测常见文档路径 |
| 只有规范文件 | 上传 JSON 或 YAML 文件 |
| 只有请求示例 | 粘贴 cURL，或上传 Postman 集合 |
| 服务需要登录 | 配置登录流程获取 Cookie，或手工设置请求头 |

导入时会过滤登录、静态资源、文档等非业务接口。

## 权限模型

| 角色 | 能力 |
|---|---|
| 系统管理员 | 管理项目、成员和审计记录 |
| 项目管理员 | 项目内全部操作和成员管理 |
| 测试人员 | 导入、生成、执行和提交缺陷 |
| 只读用户 | 查看项目、用例和运行结果 |

前端隐藏与后端权限校验同时生效，直接调用接口同样会经过鉴权。

## 测试

```powershell
python -m pip install pytest
python -m pytest tests eval\test_metrics.py -q
```

`tests/` 包含单元测试和权限、调度相关回归测试；`eval/` 提供安全、端到端和归因检查脚本。端到端脚本需要先启动数据库、mock 服务和应用。

## 项目结构

```
api-test-agent/
├── app/                 应用、编排、执行、归因、工具与安全策略
├── mock_server/         被测 mock 服务
├── mock_github/         本地 mock GitHub 服务
├── static/              测试台与变更工作台前端
├── tests/               单元测试与回归测试
├── eval/                安全、端到端和归因检查脚本
├── docs/                架构、数据模型和图片
├── main.py              FastAPI 入口
├── run_demo.py          本地启动脚本
├── run_demo.bat/.ps1    Windows 启动脚本
└── docker-compose.yml
```

## 范围

- GitHub 集成覆盖 PR 文件变更解析和人工审批后的 Issue 创建；webhook、PR 评论自动回写不在当前范围。
- LLM 用于用例生成、摘要和解释；核心执行、证据归因和外部写控制由确定性流程和服务端校验完成。
- 外部写操作必须经过人工审批并通过幂等检查。
- 本地演示默认使用 mock 服务；接入真实服务时需配置主机白名单、方法策略和凭证。

## 文档

- [架构与流程](docs/ARCHITECTURE.md)
- [数据模型](docs/SCHEMA.md)
- [演示路径与 run 44 trace](docs/DEMO.md)
- [受控场景评测口径](docs/EVALUATION.md)
