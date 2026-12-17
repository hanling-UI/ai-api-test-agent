"""变更（PR / OpenAPI diff）解析：把 PR 文件差异转成「受影响的接口」列表。"""
from __future__ import annotations

from ..models import Case, Change, ChangeEndpoint, Endpoint
from .impact import analyze_pr
from . import github


async def create_change_from_pr(db, project, repo: str, pr_number: int,
                                 user_id: int) -> Change:
    pr = await github.get_pr(repo, pr_number)
    files = await github.get_pr_files(repo, pr_number)
    head_sha = str((pr.get("head") or {}).get("sha") or "")
    base_sha = str((pr.get("base") or {}).get("sha") or "")

    existing = db.query(Change).filter(
        Change.project_id == project.id, Change.repo == repo,
        Change.pr_number == pr_number, Change.commit_sha == head_sha, Change.base_sha == base_sha,
    ).order_by(Change.id.desc()).first()

    items, warnings = await analyze_pr(repo, pr, files)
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

    covered = {eid for eid, in db.query(Case.endpoint_id).join(Endpoint).filter(
        Endpoint.project_id == project.id, Case.enabled.is_(True)).distinct()}
    for it in items:
        ep = endpoints_by_key.get((it["method"], it["path"]))
        it["endpoint_id"] = ep.id if ep else None
        if it["change_type"] in ("removed", "ambiguous"):
            it["endpoint_id"] = None
            warnings.append(it["diff_summary"])
        elif not ep or ep.id not in covered:
            it["diff_summary"] += "，未匹配启用用例"
            warnings.append("部分接口无启用用例")
    review = "，需复核：" + "、".join(dict.fromkeys(warnings)) if warnings else ""
    methods = ", ".join(sorted({i["method"] for i in items})) or "无"
    summary = f"PR #{pr_number} 改动 {len(items)} 个接口（{methods}）" + review
    if existing:
        # Never change the scope of an old run after a retry or a later import.
        previous = db.query(ChangeEndpoint).filter_by(change_id=existing.id).all()
        old = {(e.method, e.path, e.change_type, e.endpoint_id, e.diff_summary) for e in previous}
        new = {(i["method"], i["path"], i["change_type"], i["endpoint_id"], i["diff_summary"]) for i in items}
        if old == new and existing.summary == summary:
            return existing
    change = Change(
        project_id=project.id, source="github", repo=repo, pr_number=pr_number,
        commit_sha=head_sha, base_sha=base_sha,
        title=str(pr.get("title") or "")[:300],
        summary=summary,
        risk_level=risk, status="needs_review" if warnings else "open", created_by=user_id,
    )
    db.add(change)
    db.flush()

    for it in items:
        db.add(ChangeEndpoint(
            change_id=change.id,
            endpoint_id=it["endpoint_id"],
            method=it["method"], path=it["path"],
            change_type=it["change_type"], diff_summary=it["diff_summary"],
        ))
    db.commit()
    return change
