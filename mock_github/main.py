"""本地 mock GitHub：PR 读取 + Issue 写入，供离线开发与评测使用。

特殊仓库名可注入错误：repo == "forbidden" → 403；repo == "ratelimit" → 429。
"""
from fastapi import FastAPI, HTTPException, Request

app = FastAPI(title="Mock GitHub API", version="1.0.0")

ISSUES: dict[str, dict[int, dict]] = {}
_next_issue = 100

PR = {
    "number": 42,
    "title": "feat: order detail returns total; add refund endpoint",
    "state": "open",
    "head": {"sha": "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"},
    "base": {"sha": "0f1e2d3c4b5a69788796a5b4c3d2e1f001234567", "ref": "main"},
    "changed_files": 1,
}

PR_FILES = [
    {
        "filename": "openapi.json",
        "status": "modified",
        "additions": 18,
        "deletions": 3,
        "patch": (
            "@@ -120,6 +120,20 @@\n"
            "   \"/orders/{order_id}\": {\n"
            "     \"get\": {\n"
            "-      \"summary\": \"Get order\"\n"
            "+      \"summary\": \"Get order\",\n"
            "+      \"responses\": {\"200\": {\"description\": \"ok\"}}\n"
            "     }\n"
            "   },\n"
            "+  \"/refunds\": {\n"
            "+    \"post\": {\"summary\": \"Create refund\"}\n"
            "+  }\n"
            "+  \"/orders\": {\n"
            "+    \"post\": {\"summary\": \"Create order\"}\n"
            "+  }\n"
        ),
    }
]


def _repo_error(repo: str) -> None:
    if repo.lower() == "forbidden":
        raise HTTPException(403, "Resource not accessible by integration")
    if repo.lower() == "ratelimit":
        raise HTTPException(429, "API rate limit exceeded")


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/repos/{owner}/{repo}/pulls/{number}")
def get_pr(owner: str, repo: str, number: int):
    _repo_error(repo)
    if number != PR["number"]:
        raise HTTPException(404, "Not Found")
    return {**PR, "number": number}


@app.get("/repos/{owner}/{repo}/pulls/{number}/files")
def get_pr_files(owner: str, repo: str, number: int):
    _repo_error(repo)
    if number != PR["number"]:
        raise HTTPException(404, "Not Found")
    return PR_FILES


@app.post("/repos/{owner}/{repo}/issues")
async def create_issue(owner: str, repo: str, request: Request):
    _repo_error(repo)
    global _next_issue
    payload = await request.json()
    _next_issue += 1
    num = _next_issue
    ISSUES.setdefault(repo, {})[num] = {
        "number": num, "title": payload.get("title", ""), "body": payload.get("body", ""),
        "html_url": f"https://github.com/{owner}/{repo}/issues/{num}",
    }
    return ISSUES[repo][num]


@app.get("/repos/{owner}/{repo}/issues/{number}")
def get_issue(owner: str, repo: str, number: int):
    item = ISSUES.get(repo, {}).get(number)
    if item is None:
        raise HTTPException(404, "Not Found")
    return item


@app.post("/repos/{owner}/{repo}/issues/{number}/comments")
async def comment_issue(owner: str, repo: str, number: int, request: Request):
    payload = await request.json()
    return {"id": 1, "body": payload.get("body", "")}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=9100)
