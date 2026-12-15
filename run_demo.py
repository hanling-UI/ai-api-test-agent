"""在 PyCharm 里直接 Run 这个文件即可启动完整本地演示环境。

它做四件事（等价于 run_demo.bat，但不依赖 PowerShell 执行策略）：
  1. docker compose up -d db（Postgres 5434）
  2. 启动 mock 被测服务(9000) 与 mock GitHub(9100)
  3. 启动应用(8000)
  4. 保持运行，直到你点 PyCharm 的 Stop 或 Ctrl+C

如果不使用 PyCharm，命令行 `python run_demo.py` 也可以。
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    load_dotenv = None

ROOT = Path(__file__).resolve().parent
APP_PORT = int(os.environ.get("APP_PORT", "8000"))
DB_PORT = int(os.environ.get("DEMO_DB_PORT", "5434"))


def wait_port(port: int, seconds: int) -> bool:
    for _ in range(seconds):
        with socket.socket() as s:
            s.settimeout(1)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(1)
    return False


def wait_http(url: str, seconds: int) -> bool:
    for _ in range(seconds):
        try:
            urllib.request.urlopen(url, timeout=2)
            return True
        except Exception:  # noqa: BLE001
            time.sleep(1)
    return False


def port_in_use(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def load_llm_key(env: dict) -> bool:
    if env.get("OPENAI_API_KEY"):
        return True
    sibling = ROOT.parent / "gpt-researcher-hybrid-retrieval" / ".env"
    if not sibling.exists():
        return False
    for line in sibling.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("OPENAI_API_KEY=") and not env.get("OPENAI_API_KEY"):
            env["OPENAI_API_KEY"] = line.split("=", 1)[1].strip()
        if line.startswith("OPENAI_BASE_URL=") and not env.get("OPENAI_BASE_URL"):
            env["OPENAI_BASE_URL"] = line.split("=", 1)[1].strip()
    return bool(env.get("OPENAI_API_KEY"))


def main() -> int:
    os.chdir(ROOT)
    # 读取本地 .env（环境变量优先）：用于 USE_REAL_GITHUB / GITHUB_* / OPENAI_* 等配置
    if load_dotenv is not None:
        load_dotenv(ROOT / ".env", override=False)
    # 不在当前进程里保留系统代理，避免 .env 里的异常代理变量影响本地健康检查
    for k in list(os.environ):
        if k.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
            os.environ.pop(k, None)
    real_github = os.environ.get("USE_REAL_GITHUB", "").strip().lower() in ("1", "true", "yes", "on")
    ports = [APP_PORT, 9000] if real_github else [APP_PORT, 9000, 9100]
    for p in ports:
        if port_in_use(p):
            print(f"端口 {p} 已被占用：请先停掉占用它的进程（PyCharm 里 Stop 上一次的运行）。")
            return 1
    (ROOT / "logs").mkdir(exist_ok=True)

    # 本地演示不依赖系统代理；同时避免某些环境下代理变量格式异常导致 httpx 初始化失败
    env = os.environ.copy()
    for k in list(env):
        if k.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
            env.pop(k, None)

    env["DATABASE_URL"] = f"postgresql+psycopg://postgres:postgres@127.0.0.1:{DB_PORT}/postgres"
    env["TARGET_BASE_URL"] = "http://127.0.0.1:9000"
    if real_github:
        if not env.get("GITHUB_TOKEN"):
            print("USE_REAL_GITHUB=1 但缺少 GITHUB_TOKEN（请在 .env 或环境变量中设置）")
            return 1
        if not env.get("GITHUB_REPO"):
            print("USE_REAL_GITHUB=1 但缺少 GITHUB_REPO（owner/repo）")
            return 1
        env.setdefault("GITHUB_API_BASE", "https://api.github.com")
        print(f"真实 GitHub 模式：{env['GITHUB_API_BASE']} / {env['GITHUB_REPO']}（不会启动 mock GitHub）")
    else:
        env["GITHUB_API_BASE"] = "http://127.0.0.1:9100"
        env["GITHUB_REPO"] = "demo/demo-store"
        env["GITHUB_TOKEN"] = ""  # mock 模式不把真实 token 传给本地 mock（空串会回退到 mock-token）
    has_key = load_llm_key(env)

    if not port_in_use(DB_PORT):
        print("启动数据库 docker compose up -d db ...")
        subprocess.call(["docker", "compose", "up", "-d", "db"])
        if not wait_port(DB_PORT, 60):
            print(f"数据库 127.0.0.1:{DB_PORT} 未就绪。请确认 Docker Desktop 已启动。")
            return 1

    procs: list[subprocess.Popen] = []
    handles = []
    try:
        svc_list = [("mock", ["-m", "uvicorn", "mock_server.main:app", "--host", "127.0.0.1", "--port", "9000"])]
        if not real_github:
            svc_list.append(("mockgh", ["-m", "uvicorn", "mock_github.main:app", "--host", "127.0.0.1", "--port", "9100"]))
        for name, args in svc_list:
            out = open(ROOT / "logs" / f"{name}.out.log", "w", encoding="utf-8")
            err = open(ROOT / "logs" / f"{name}.err.log", "w", encoding="utf-8")
            handles += [out, err]
            procs.append(subprocess.Popen([sys.executable, *args], env=env, stdout=out, stderr=err))

        if not wait_http("http://127.0.0.1:9000/health", 30):
            print("mock 被测服务未就绪，查看 logs/mock.err.log。")
            return 1
        if not real_github and not wait_http("http://127.0.0.1:9100/health", 30):
            print("mock GitHub 未就绪，查看 logs/mockgh.err.log。")
            return 1

        app_out = open(ROOT / "logs" / "app.out.log", "w", encoding="utf-8")
        app_err = open(ROOT / "logs" / "app.err.log", "w", encoding="utf-8")
        handles += [app_out, app_err]
        app = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(APP_PORT)],
            env=env, stdout=app_out, stderr=app_err,
        )
        if not wait_http(f"http://127.0.0.1:{APP_PORT}/health", 60):
            print("应用未就绪，查看 logs/app.err.log。")
            return 1

        print("")
        print("演示环境已启动：")
        print(f"  测试台        http://127.0.0.1:{APP_PORT}")
        print(f"  变更工作台    http://127.0.0.1:{APP_PORT}/changes")
        print("  账号          tester@demo.com / demo1234（管理员 admin@demo.com / demo1234）")
        print("  Agent 模式    " + ("已配置模型 key" if has_key else "未配置 OPENAI_API_KEY，会自动降级为流水线"))
        print("  GitHub       " + (f"真实接口 {env['GITHUB_API_BASE']} / {env['GITHUB_REPO']}" if real_github else "mock 127.0.0.1:9100 / demo/demo-store"))
        print("  数据库        docker compose db（127.0.0.1:%d）" % DB_PORT)
        print("")
        print("保持这个运行窗口不关；点 PyCharm 的 Stop 或按 Ctrl+C 停止全部服务。")
        app.wait()
        return 0
    except KeyboardInterrupt:
        return 0
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for h in handles:
            try:
                h.close()
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    raise SystemExit(main())
