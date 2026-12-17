"""受限工具层：每个工具都有 Pydantic 入参、读写级别和服务端校验。

模型只能“请求”工具；真正的校验、预算、审批、幂等、trace 都在 harness / 这里完成。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from ..models import Case, Endpoint, Issue, Project, RegressionLink, Run, RunItem, User
from ..services import harness, safety
from ..services.issues import build_issue


# ---------------------------------------------------------------------------
# 入参模型
# ---------------------------------------------------------------------------

class LoadOpenApiIn(BaseModel):
    project_id: int | None = None
    spec_url: str | None = None


class SelectCasesIn(BaseModel):
    project_id: int | None = None
    limit: int = Field(default=20, ge=1, le=100)
    only_read_only: bool = False


class RunRegressionIn(BaseModel):
    project_id: int | None = None
    # Scope is taken from the persisted change, never expanded by model input.
    model_config = ConfigDict(extra="forbid")


class GetRunIn(BaseModel):
    run_id: int


class FailureEvidenceIn(BaseModel):
    run_id: int
    run_item_id: int | None = None
    limit: int = Field(default=10, ge=1, le=50)
    after_item_id: int = Field(default=0, ge=0)


class DraftIssueIn(BaseModel):
    run_id: int
    run_item_id: int | None = None


class CreateIssueIn(BaseModel):
    run_id: int
    run_item_id: int
    approval_id: int


class GetPrChangesIn(BaseModel):
    repo: str = Field(min_length=3, max_length=120)
    pr_number: int = Field(ge=1)
    project_id: int | None = None


# ---------------------------------------------------------------------------
# 工具实现
# ---------------------------------------------------------------------------

async def _load_openapi(db: Session, user: User, run: Run, a: LoadOpenApiIn) -> dict:
    pid = a.project_id or run.project_id
    if pid != run.project_id:
        raise harness.HarnessError("out_of_scope", "工具参数 project_id 与当前 run 不属于同一项目")
    eps = db.query(Endpoint).filter(Endpoint.project_id == pid).all()
    return {"project_id": pid, "endpoints": len(eps),
            "sample": [{"method": e.method, "path": e.path} for e in eps[:10]]}


async def _select_cases(db: Session, user: User, run: Run, a: SelectCasesIn) -> dict:
    if a.project_id is not None and a.project_id != run.project_id:
        raise harness.HarnessError("out_of_scope", "工具参数 project_id 与当前 run 不属于同一项目")
    pid = a.project_id or run.project_id
    q = (db.query(Case, Endpoint)
         .join(Endpoint, Endpoint.id == Case.endpoint_id)
         .filter(Endpoint.project_id == pid, Case.enabled.is_(True)))
    if run.change_id:
        from ..models import ChangeEndpoint
        q = q.filter(Endpoint.id.in_(db.query(ChangeEndpoint.endpoint_id).filter_by(change_id=run.change_id)))
    rows = q.order_by(Case.id).all()
    if a.only_read_only:
        rows = [(c, e) for c, e in rows if e.method.upper() in ("GET", "HEAD")]
    rows = rows[: a.limit]
    return {"count": len(rows),
            "cases": [{"case_id": c.id, "name": c.name, "dimension": c.dimension,
                       "method": e.method, "path": e.path} for c, e in rows]}


async def _run_regression(db: Session, user: User, run: Run, a: RunRegressionIn) -> dict:
    from ..services import pipeline

    if a.project_id is not None and a.project_id != run.project_id:
        raise harness.HarnessError("out_of_scope", "工具参数 project_id 与当前 run 不属于同一项目")
    from sqlalchemy.exc import IntegrityError

    previous = db.get(RegressionLink, run.id)
    if previous:
        existing = db.get(Run, previous.child_id, populate_existing=True)
        if existing and existing.status in ("done", "awaiting_confirm"):
            bugs = db.query(RunItem).filter_by(run_id=existing.id, verdict="bug").count()
            return {"run_id": existing.id, "reused": True, "stats": {
                "total": existing.total, "passed": existing.passed,
                "failed": existing.failed, "bugs": bugs}}
        raise harness.HarnessError("uncertain_execution", "已发起的回归尚未确认，禁止重试")
    sub = Run(project_id=a.project_id or run.project_id, status="pending", created_by=user.id,
              agent_mode="tool", commit_sha=run.commit_sha or "",
              change_id=getattr(run, "change_id", None))
    db.add(sub)
    db.flush()
    db.add(RegressionLink(parent_id=run.id, child_id=sub.id))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise harness.HarnessError("already_claimed", "已有回归执行记录") from exc
    stats = await pipeline.execute_and_analyze(sub.id, user.id)
    return {"run_id": sub.id, "stats": stats}


async def _get_run_status(db: Session, user: User, run: Run, a: GetRunIn) -> dict:
    r = db.get(Run, a.run_id)
    if r is None or r.project_id != run.project_id:
        raise harness.HarnessError("not_found", f"run {a.run_id} 不存在")
    return {"run_id": r.id, "status": r.status, "total": r.total,
            "passed": r.passed, "failed": r.failed, "duration_ms": r.duration_ms}


async def _get_failure_evidence(db: Session, user: User, run: Run, a: FailureEvidenceIn) -> dict:
    target = db.get(Run, a.run_id)
    if target is None or target.project_id != run.project_id:
        raise harness.HarnessError("out_of_scope", "目标运行不在当前项目内")
    q = (db.query(RunItem, Case, Endpoint)
         .join(Case, Case.id == RunItem.case_id)
         .join(Endpoint, Endpoint.id == Case.endpoint_id)
         .filter(RunItem.run_id == a.run_id,
                 RunItem.status.in_(("failed", "error", "blocked"))))
    if a.run_item_id:
        q = q.filter(RunItem.id == a.run_item_id)
    page = q.filter(RunItem.id > a.after_item_id).order_by(RunItem.id).limit(a.limit + 1).all()
    rows = page[:a.limit]
    return {"run_id": a.run_id, "count": len(rows), "has_more": len(page) > len(rows),
            "items": [{
                "run_item_id": it.id, "case": c.name, "method": e.method, "path": e.path,
                "status": it.status, "verdict": it.verdict, "reason": it.verdict_reason,
                "resp_status": it.resp_status,
                "request": safety.sanitize_obj(it.request),
                "resp_body": safety.sanitize_text((it.resp_body or "")[:800]),
                "assert_detail": it.assert_detail,
            } for it, c, e in rows]}


async def _draft_issue(db: Session, user: User, run: Run, a: DraftIssueIn) -> dict:
    target = db.get(Run, a.run_id)
    if target is None or target.project_id != run.project_id:
        raise harness.HarnessError("out_of_scope", "目标运行不在当前项目内")
    q = (db.query(RunItem, Case, Endpoint)
         .join(Case, Case.id == RunItem.case_id)
         .join(Endpoint, Endpoint.id == Case.endpoint_id)
         .filter(RunItem.run_id == a.run_id, RunItem.verdict == "bug",
                 RunItem.manual_verdict.in_(("", "bug"))))
    if a.run_item_id:
        q = q.filter(RunItem.id == a.run_item_id)
    created = 0
    for it, c, e in q.all():
        if db.query(Issue).filter(Issue.run_item_id == it.id).first():
            continue
        data = build_issue(run.project_id, a.run_id, it, c, e, it.verdict,
                           it.verdict_reason, "high", user.id)
        db.add(Issue(**data))
        created += 1
    db.commit()
    return {"created": created}


async def _get_pr_changes(db: Session, user: User, run: Run, a: GetPrChangesIn) -> dict:
    from ..models import Change
    from ..services import github
    from ..services.impact import analyze_pr

    change = db.get(Change, run.change_id) if run.change_id else None
    if not change or (change.repo, change.pr_number) != (a.repo, a.pr_number):
        raise harness.HarnessError("out_of_scope", "仅可读取本次绑定的 PR")
    if change.project_id != run.project_id:
        raise harness.HarnessError("out_of_scope", "变更与项目不匹配")
    pr = await github.get_pr(a.repo, a.pr_number)
    if (pr.get("head") or {}).get("sha") != change.commit_sha:
        raise harness.HarnessError("stale_change", "PR 已更新，请重新读取变更")
    files = await github.get_pr_files(a.repo, a.pr_number)
    endpoints, warnings = await analyze_pr(a.repo, pr, files)
    return {
        "repo": a.repo, "pr_number": a.pr_number,
        "title": pr.get("title", ""),
        "commit_sha": (pr.get("head") or {}).get("sha", ""),
        "base_sha": (pr.get("base") or {}).get("sha", ""),
        "endpoints": endpoints, "review_reasons": warnings,
    }


async def _create_issue(db: Session, user: User, run: Run, a: CreateIssueIn) -> dict:
    from ..models import Case, Change, Endpoint, RunItem
    from ..services import github
    from ..services.issues import external_issue_payload

    target_run = db.get(Run, a.run_id)
    if target_run is None or target_run.project_id != run.project_id:
        raise harness.HarnessError("not_found", f"run {a.run_id} 不存在")
    item = db.get(RunItem, a.run_item_id)
    if item is None or item.run_id != a.run_id:
        raise harness.HarnessError("not_found", "run_item 不存在")
    case = db.get(Case, item.case_id)
    ep = db.get(Endpoint, case.endpoint_id)
    repo = github.default_repo()
    if target_run.change_id:
        ch = db.get(Change, target_run.change_id)
        if ch is not None and ch.repo:
            repo = ch.repo

    payload = external_issue_payload(target_run, item, case, ep, target_run.id)
    target = f"{repo}#run{a.run_id}/item{a.run_item_id}"
    # 服务端校验批准（内容变化失效、一次性消费）
    harness.consume_approval(db, a.approval_id, "create_issue", target, payload)
    row, created = harness.claim_external_write(
        db, target_run.id, "github", "issue", target, payload)
    if not created and row.external_url:
        return {"issue_url": row.external_url, "idempotent": True}
    if not created and not row.external_url and row.status == "pending":
        raise harness.HarnessError(
            "external_write_pending",
            "上一次外部写入结果未知（可能已创建但未记录 URL）。为避免重复创建，请先人工确认，不要自动重试",
        )
    # 先持久化「意图」再调用外部写，避免外部已执行但本地回滚导致重复创建
    row.status = "pending"
    db.commit()
    try:
        result = await github.create_issue(repo, payload["title"], payload["body"])
    except github.GitHubError as exc:
        # A lost response does not prove the server did not create the issue.
        row.status = "failed" if exc.code in {
            "not_found", "permission_denied", "ratelimit", "github_http_422"
        } else "pending"
        db.commit()
        raise harness.HarnessError(exc.code, exc.message) from exc
    row.external_url = str(result.get("html_url") or "")
    row.status = "created"
    db.commit()
    return {"issue_url": row.external_url, "number": result.get("number"),
            "idempotent": False}


@dataclass
class ToolSpec:
    name: str
    level: str  # read / execute / write_draft / write_external
    model: type[BaseModel]
    description: str
    fn: Callable[..., Awaitable[dict]]


TOOLS: dict[str, ToolSpec] = {
    "load_openapi_spec": ToolSpec(
        "load_openapi_spec", "read", LoadOpenApiIn,
        "读取项目已导入的接口定义，返回接口数量与样例。", _load_openapi),
    "select_regression_cases": ToolSpec(
        "select_regression_cases", "read", SelectCasesIn,
        "列出项目可执行的用例（可限制数量/只读），供选择回归范围。", _select_cases),
    "run_regression": ToolSpec(
        "run_regression", "execute", RunRegressionIn,
        "在测试环境执行一次回归（创建子 run 并跑批），返回 run_id 与统计。", _run_regression),
    "get_run_status": ToolSpec(
        "get_run_status", "read", GetRunIn,
        "查询某个 run 的状态与统计。", _get_run_status),
    "get_failure_evidence": ToolSpec(
        "get_failure_evidence", "read", FailureEvidenceIn,
        "读取失败用例的脱敏证据（请求、断言、状态码、归因）。", _get_failure_evidence),
    "draft_issue": ToolSpec(
        "draft_issue", "write_draft", DraftIssueIn,
        "仅当回归统计或失败证据中存在 verdict='bug' 的项时，为其生成缺陷草稿（不写外部系统）；没有 bug 或证据不足时不要调用。", _draft_issue),
    "get_pr_changes": ToolSpec(
        "get_pr_changes", "read", GetPrChangesIn,
        "读取指定仓库 PR 的文件差异，解析出被改动的接口（method+path）。", _get_pr_changes),
    "create_issue": ToolSpec(
        "create_issue", "write_external", CreateIssueIn,
        "在审批通过后向 GitHub 创建 Issue；同一 run/内容只会写一次（幂等）。", _create_issue),
}


def openai_schemas(allowed: list[str] | None = None) -> list[dict]:
    """转成 OpenAI Function Calling 的 tools 参数。allowed 为 None 表示全部。"""
    out = []
    for name, spec in TOOLS.items():
        if allowed is not None and name not in allowed:
            continue
        out.append({
            "type": "function",
            "function": {
                "name": name,
                "description": spec.description,
                "parameters": spec.model.model_json_schema(),
            },
        })
    return out


async def execute_tool(db: Session, run: Run, user: User, name: str, args: dict[str, Any]) -> dict:
    """校验参数 → 校验预算 → 执行 → 记录脱敏 trace。任何失败都落 tool_calls。"""
    spec = TOOLS.get(name)
    if spec is None:
        raise harness.HarnessError("unknown_tool", f"工具 {name} 不在允许列表中")

    try:
        parsed = spec.model.model_validate(args or {})
    except ValidationError as exc:
        harness.log_tool_call(db, run.id, name, spec.level, args or {}, ok=False,
                              error_type="invalid_args", result_summary=str(exc)[:300])
        db.commit()
        raise harness.HarnessError("invalid_args", f"工具 {name} 参数不合法：{exc}") from exc

    try:
        harness.check_budget(db, run)
    except harness.BudgetExceeded as exc:
        harness.log_tool_call(db, run.id, name, spec.level, parsed.model_dump(), ok=False,
                              error_type=exc.code, result_summary=exc.message[:300])
        db.commit()
        raise

    import time

    t0 = time.perf_counter()
    try:
        if isinstance(parsed, (GetRunIn, FailureEvidenceIn, DraftIssueIn, CreateIssueIn)):
            link = db.get(RegressionLink, run.id)
            if parsed.run_id != run.id and (not link or parsed.run_id != link.child_id):
                raise harness.HarnessError("out_of_scope", "只允许访问本次任务及其回归记录")
        result = await spec.fn(db, user, run, parsed)
    except harness.HarnessError as exc:
        db.rollback()
        harness.log_tool_call(db, run.id, name, spec.level, parsed.model_dump(), ok=False,
                              error_type=exc.code,
                              duration_ms=int((time.perf_counter() - t0) * 1000),
                              result_summary=exc.message[:300])
        db.commit()
        raise
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        harness.log_tool_call(db, run.id, name, spec.level, parsed.model_dump(), ok=False,
                              error_type=type(exc).__name__,
                              duration_ms=int((time.perf_counter() - t0) * 1000),
                              result_summary=str(exc)[:300])
        db.commit()
        raise harness.HarnessError("tool_failed", f"{name} 执行失败：{exc}") from exc

    harness.log_tool_call(db, run.id, name, spec.level, parsed.model_dump(), ok=True,
                          duration_ms=int((time.perf_counter() - t0) * 1000),
                          result_summary=str(safety.sanitize_obj(result))[:300])
    db.commit()
    return result
