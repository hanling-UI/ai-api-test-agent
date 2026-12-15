"""受限工具层：每个工具都有 Pydantic 入参、读写级别和服务端校验。

模型只能“请求”工具；真正的校验、预算、审批、幂等、trace 都在 harness / 这里完成。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from ..models import Case, Endpoint, Issue, Project, Run, RunItem, User
from ..services import harness
from ..services.issues import build_issue


# ---------------------------------------------------------------------------
# 入参模型
# ---------------------------------------------------------------------------

class LoadOpenApiIn(BaseModel):
    project_id: int | None = None
    spec_url: str | None = None


class SelectCasesIn(BaseModel):
    project_id: int
    limit: int = Field(default=20, ge=1, le=100)
    only_read_only: bool = False


class RunRegressionIn(BaseModel):
    project_id: int
    case_ids: list[int] | None = None
    max_cases: int = Field(default=50, ge=1, le=200)


class GetRunIn(BaseModel):
    run_id: int


class FailureEvidenceIn(BaseModel):
    run_id: int
    run_item_id: int | None = None
    limit: int = Field(default=10, ge=1, le=50)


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
    eps = db.query(Endpoint).filter(Endpoint.project_id == pid).all()
    return {"project_id": pid, "endpoints": len(eps),
            "sample": [{"method": e.method, "path": e.path} for e in eps[:10]]}


async def _select_cases(db: Session, user: User, run: Run, a: SelectCasesIn) -> dict:
    q = (db.query(Case, Endpoint)
         .join(Endpoint, Endpoint.id == Case.endpoint_id)
         .filter(Endpoint.project_id == a.project_id, Case.enabled.is_(True)))
    rows = q.order_by(Case.id).all()
    if a.only_read_only:
        rows = [(c, e) for c, e in rows if e.method.upper() in ("GET", "HEAD")]
    rows = rows[: a.limit]
    return {"count": len(rows),
            "cases": [{"case_id": c.id, "name": c.name, "dimension": c.dimension,
                       "method": e.method, "path": e.path} for c, e in rows]}


async def _run_regression(db: Session, user: User, run: Run, a: RunRegressionIn) -> dict:
    from ..services import pipeline

    sub = Run(project_id=a.project_id, status="pending", created_by=user.id,
              agent_mode="tool", commit_sha=run.commit_sha or "")
    db.add(sub)
    db.commit()
    stats = await pipeline.execute_and_analyze(sub.id, user.id)
    return {"run_id": sub.id, "stats": stats}


async def _get_run_status(db: Session, user: User, run: Run, a: GetRunIn) -> dict:
    r = db.get(Run, a.run_id)
    if r is None:
        raise harness.HarnessError("not_found", f"run {a.run_id} 不存在")
    return {"run_id": r.id, "status": r.status, "total": r.total,
            "passed": r.passed, "failed": r.failed, "duration_ms": r.duration_ms}


async def _get_failure_evidence(db: Session, user: User, run: Run, a: FailureEvidenceIn) -> dict:
    from ..services import safety

    q = (db.query(RunItem, Case, Endpoint)
         .join(Case, Case.id == RunItem.case_id)
         .join(Endpoint, Endpoint.id == Case.endpoint_id)
         .filter(RunItem.run_id == a.run_id,
                 RunItem.status.in_(("failed", "error", "blocked"))))
    if a.run_item_id:
        q = q.filter(RunItem.id == a.run_item_id)
    rows = q.order_by(RunItem.id).all()[: a.limit]
    return {"run_id": a.run_id, "count": len(rows),
            "items": [{
                "run_item_id": it.id, "case": c.name, "method": e.method, "path": e.path,
                "status": it.status, "verdict": it.verdict, "reason": it.verdict_reason,
                "resp_status": it.resp_status,
                "request": safety.sanitize_obj(it.request),
                "resp_body": safety.sanitize_text((it.resp_body or "")[:800]),
                "assert_detail": it.assert_detail,
            } for it, c, e in rows]}


async def _draft_issue(db: Session, user: User, run: Run, a: DraftIssueIn) -> dict:
    q = (db.query(RunItem, Case, Endpoint)
         .join(Case, Case.id == RunItem.case_id)
         .join(Endpoint, Endpoint.id == Case.endpoint_id)
         .filter(RunItem.run_id == a.run_id, RunItem.verdict == "bug"))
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
        "为判为 bug 的失败项生成缺陷草稿（不写外部系统）。", _draft_issue),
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

    with harness.Stopwatch() as sw:
        try:
            result = await spec.fn(db, user, run, parsed)
        except harness.HarnessError as exc:
            harness.log_tool_call(db, run.id, name, spec.level, parsed.model_dump(), ok=False,
                                  error_type=exc.code, duration_ms=sw.ms,
                                  result_summary=exc.message[:300])
            db.commit()
            raise
        except Exception as exc:  # noqa: BLE001
            harness.log_tool_call(db, run.id, name, spec.level, parsed.model_dump(), ok=False,
                                  error_type=type(exc).__name__, duration_ms=sw.ms,
                                  result_summary=str(exc)[:300])
            db.commit()
            raise harness.HarnessError("tool_failed", f"{name} 执行失败：{exc}") from exc

    harness.log_tool_call(db, run.id, name, spec.level, parsed.model_dump(), ok=True,
                          duration_ms=sw.ms, result_summary=str(result)[:300])
    db.commit()
    return result
