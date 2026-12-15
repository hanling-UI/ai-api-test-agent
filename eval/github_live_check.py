"""真实 GitHub 只读连通性检查（不会创建/修改 Issue）。

用法（先在 api-test-agent/.env 或环境变量里配置 USE_REAL_GITHUB=1、
GITHUB_TOKEN、GITHUB_REPO；可选 GITHUB_API_BASE）：
    python eval/github_live_check.py [PR号]

检查内容：
1) token 能访问目标仓库（GET /repos/{repo}，看仓库返回，不打印 token）；
2) 可选：读取指定 PR、其 files 并解析变更接口（与线上流程同一解析器）。
不会调用任何写接口。
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")


def _require_config() -> tuple[str, str, str]:
    real = os.getenv("USE_REAL_GITHUB", "").strip().lower() in ("1", "true", "yes", "on")
    base = os.getenv("GITHUB_API_BASE") or ("https://api.github.com" if real else "")
    token = os.getenv("GITHUB_TOKEN") or ""
    repo = os.getenv("GITHUB_REPO") or ""
    if not base or not token or not repo:
        print("未配置完整。请在 .env 中设置：USE_REAL_GITHUB=1、GITHUB_TOKEN、GITHUB_REPO=owner/repo，"
              "或在 PowerShell 中临时设置同名环境变量。")
        print("（GITHUB_API_BASE 可省略，真实模式默认 https://api.github.com）")
        raise SystemExit(2)
    os.environ.setdefault("GITHUB_API_BASE", base)
    return base.rstrip("/"), token, repo


async def main() -> int:
    base, token, repo = _require_config()
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "User-Agent": "api-test-agent-live-check"}
    async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
        r = await client.get(f"{base}/repos/{repo}", headers=headers)
        if r.status_code != 200:
            print(f"仓库访问失败：HTTP {r.status_code}（检查 token 权限/仓库名；不打印 token）")
            try:
                msg = r.json().get("message", "")
            except Exception:  # noqa: BLE001
                msg = r.text[:200]
            if msg:
                print("GitHub 返回：", msg)
            return 1
        info = r.json()
        print(f"仓库可访问：{info.get('full_name')}（private={info.get('private')}）")

    # 写权限无法在不创建 Issue 的情况下验证；这里最多检查 Issues 读取
    async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
        r = await client.get(f"{base}/repos/{repo}/issues?per_page=1", headers=headers)
        print("Issues 读取：", "OK" if r.status_code == 200 else f"HTTP {r.status_code}")

    if len(sys.argv) > 1:
        try:
            pr_number = int(sys.argv[1])
        except ValueError:
            print("PR 号必须是数字")
            return 2
        from app.services import github

        try:
            pr = await github.get_pr(repo, pr_number)
            files = await github.get_pr_files(repo, pr_number)
        except Exception as exc:  # noqa: BLE001
            print(f"读取 PR 失败：{type(exc).__name__}: {exc}")
            return 1
        endpoints = github.parse_changed_endpoints(files)
        print(f"PR #{pr_number}: {pr.get('title')}")
        print(f"文件数：{len(files)}；可解析变更接口数：{len(endpoints)}")
        for e in endpoints:
            print(f"  {e['method']} {e['path']}")
        if not endpoints:
            print("提示：解析器只扫描文件名含 openapi/swagger/api-doc/apispec 的文件；"
                  "PR 没改这类文件时 0 个接口是正常现象。")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
