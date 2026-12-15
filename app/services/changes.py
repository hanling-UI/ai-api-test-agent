"""变更（PR / OpenAPI diff）解析：把 PR 文件差异转成「受影响的接口」列表。"""
from __future__ import annotations

from ..models import Change, ChangeEndpoint, Endpoint
from . import github


async def create_change_from_pr(db, project, repo: str, pr_number: int,
                                 user_id: int) -> Change:
    pr = await github.get_pr(repo, pr_number)
    files = await github.get_pr_files(repo, pr_number)
    head_sha = str((pr.get("head") or {}).get("sha") or "")
    base_sha = str((pr.get("base") or {}).get("sha") or "")

    existing = db.query(Change).filter(
        Change.project_id == project.id, Change.repo == repo,
        Change.pr_number == pr_number, Change.commit_sha == head_sha,
    ).first()
    if existing is not None:
        return existing

    items = github.parse_changed_endpoints(files)
    endpoints_by_key = {
        (e.method.upper(), e.path): e
        for e in db.query(Endpoint).filter(Endpoint.project_id == project.id).all()
    }
    write_methods = {"POST", "PUT", "PATCH", "DELETE"}
    risk = "low"
    if any(it["method"] in write_methods for it in items):
        risk = "high"
    elif items:
        risk = "medium"

    change = Change(
        project_id=project.id, source="github", repo=repo, pr_number=pr_number,
        commit_sha=head_sha, base_sha=base_sha,
        title=str(pr.get("title") or "")[:300],
        summary=f"PR #{pr_number} 改动 {len(items)} 个接口（{', '.join(sorted({i['method'] for i in items})) or '无'}）",
        risk_level=risk, status="open", created_by=user_id,
    )
    db.add(change)
    db.flush()

    for it in items:
        ep = endpoints_by_key.get((it["method"], it["path"]))
        db.add(ChangeEndpoint(
            change_id=change.id,
            endpoint_id=ep.id if ep else None,
            method=it["method"], path=it["path"],
            change_type="modified" if ep else "added",
            diff_summary="PR diff 检测到该接口",
        ))
    db.commit()
    return change
