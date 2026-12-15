"""GitHub 集成（第一版对接本地 mock，接口与真实 GitHub REST 一致）。

- 只读：PR 元数据、PR 文件 diff；
- 写：创建 Issue / 评论 —— 只在审批通过后调用（create_issue 工具）；
- 错误分类：权限不足 / rate limit / 不存在 / 网络与超时，调用方据此给出明确状态。
"""
from __future__ import annotations

import os
import re

import httpx


class GitHubError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def base_url() -> str:
    return (os.getenv("GITHUB_API_BASE") or "http://127.0.0.1:9100").rstrip("/")


def token() -> str:
    return os.getenv("GITHUB_TOKEN") or "mock-token"


def default_repo() -> str:
    return os.getenv("GITHUB_REPO") or "demo/demo-store"


def _headers() -> dict:
    return {"Authorization": f"Bearer {token()}", "Accept": "application/vnd.github+json",
            "User-Agent": "api-test-agent"}


async def _request(method: str, path: str, json_body: dict | None = None) -> dict | list:
    url = base_url() + path
    try:
        async with httpx.AsyncClient(timeout=8.0, trust_env=False) as client:
            resp = await client.request(method, url, json=json_body, headers=_headers())
    except Exception as exc:  # noqa: BLE001
        raise GitHubError("github_unreachable", f"GitHub 接口不可达：{type(exc).__name__}") from exc

    if resp.status_code == 200 or resp.status_code == 201:
        try:
            return resp.json()
        except Exception as exc:  # noqa: BLE001
            raise GitHubError("bad_response", "GitHub 返回了无法解析的内容") from exc
    if resp.status_code == 403:
        # 权限不足或 rate limit 由响应 body 区分（真实 GitHub 也会返回 403 + 提示）
        msg = resp.text[:300]
        if "rate limit" in msg.lower():
            raise GitHubError("ratelimit", f"GitHub 触发限流：{msg}")
        raise GitHubError("permission_denied", f"GitHub 权限不足：{msg}")
    if resp.status_code == 429:
        raise GitHubError("ratelimit", "GitHub 触发限流（429）")
    if resp.status_code == 404:
        raise GitHubError("not_found", "PR/仓库不存在（404）")
    raise GitHubError(f"github_http_{resp.status_code}", resp.text[:300])


async def get_pr(repo: str, number: int) -> dict:
    return await _request("GET", f"/repos/{repo}/pulls/{number}")  # type: ignore[return-value]


async def get_pr_files(repo: str, number: int) -> list[dict]:
    data = await _request("GET", f"/repos/{repo}/pulls/{number}/files")
    return data if isinstance(data, list) else []  # type: ignore[return-value]


async def create_issue(repo: str, title: str, body: str, labels: list[str] | None = None) -> dict:
    return await _request("POST", f"/repos/{repo}/issues",
                          {"title": title, "body": body, "labels": labels or []})  # type: ignore[return-value]


async def comment_issue(repo: str, number: int, body: str) -> dict:
    return await _request("POST", f"/repos/{repo}/issues/{number}/comments", {"body": body})  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# 从 PR 文件 diff 中解析被改动的接口（OpenAPI 的路径/方法）
# ---------------------------------------------------------------------------

_PATH_LINE = re.compile(r'^[\s+]\s*["\']?(/[A-Za-z0-9_\-/{}.]+)["\']?\s*:\s*\{?\s*$')
_METHOD_LINE = re.compile(r'^[\s+]\s*["\']?(get|post|put|patch|delete|head|options)\s*["\']?\s*:\s*')


def parse_changed_endpoints(files: list[dict]) -> list[dict]:
    """扫描 openapi/swagger 文件 patch，返回 [{method, path}]（去重、保序）。

    patch 里新增接口时 /path 与 method 行通常前面是 '+'；如果改的是已有接口的字段，
    这两行会是上下文行（前导空格），真正带 '+' 的只是该接口内部的字段。
    所以：路径/方法从任意行（+ 或空格）识别；只有出现 '+' 行时才算这个接口被改动。
    """
    out: list[dict] = []
    seen = set()
    for f in files or []:
        name = str(f.get("filename") or "").lower()
        if not any(k in name for k in ("openapi", "swagger", "api-doc", "apispec")):
            continue
        current_path = None
        current_method = None
        for raw in str(f.get("patch") or "").splitlines():
            line = raw.rstrip()
            if line.startswith("@@"):
                current_path = None
                current_method = None
                continue
            m_path = _PATH_LINE.match(line)
            if m_path:
                current_path = m_path.group(1)
                continue
            m_method = _METHOD_LINE.match(line)
            if m_method and current_path:
                current_method = m_method.group(1).upper()
                if line.lstrip().startswith("+"):
                    key = (current_method, current_path)
                    if key not in seen:
                        seen.add(key)
                        out.append({"method": key[0], "path": key[1]})
                continue
            if line.startswith("+") and current_path and current_method:
                key = (current_method, current_path)
                if key not in seen:
                    seen.add(key)
                    out.append({"method": key[0], "path": key[1]})
    return out
