"""一次完整跑批：执行 → 归因 → 生成缺陷草稿。

这是纯函数式的编排（不依赖 LangGraph），graph.py 会复用它；
万一图编排出问题，API 可以退回这里，保证演示不中断。
"""
import time
from datetime import datetime, timezone

from ..db import SessionLocal
from ..models import Case, Endpoint, Issue, Project, Run, RunItem
from .executor import execute_run
from .issues import build_issue


def _now():
    return datetime.now(timezone.utc)


def prepare_run(run_id: int) -> tuple[Run, Project] | tuple[None, None]:
    db = SessionLocal()
    try:
        run = db.get(Run, run_id)
        if run is None:
            return None, None
        project = db.get(Project, run.project_id)
        run.status = "running"
        db.commit()
        db.refresh(run)
        return run, project
    finally:
        db.close()


async def execute_phase(run_id: int) -> dict:
    db = SessionLocal()
    try:
        run = db.get(Run, run_id)
        project = db.get(Project, run.project_id)
        started = time.perf_counter()
        await execute_run(db, run, project, project.auth_token or "", project.custom_headers or {})
        run.duration_ms = int((time.perf_counter() - started) * 1000)
        db.commit()
        return {"total": run.total, "passed": run.passed, "failed": run.failed}
    finally:
        db.close()


def _baseline_for(db, project_id: int, case_id: int, run_id: int) -> dict | None:
    """同一用例在本次 run 之前的最近一次结果（用于回归/既存证据）。"""
    row = (
        db.query(RunItem, Run.id)
        .join(Run, Run.id == RunItem.run_id)
        .filter(Run.project_id == project_id, Run.id < run_id, RunItem.case_id == case_id)
        .order_by(Run.id.desc())
        .first()
    )
    if row is None:
        return None
    item, rid = row
    return {"run_id": rid, "status": item.status, "verdict": item.verdict}


async def triage_phase(run_id: int) -> dict:
    from .triage_layers import TRIAGE_VERSION, classify

    db = SessionLocal()
    try:
        run = db.get(Run, run_id)
        rows = (
            db.query(RunItem, Case, Endpoint)
            .join(Case, Case.id == RunItem.case_id)
            .join(Endpoint, Endpoint.id == Case.endpoint_id)
            .filter(RunItem.run_id == run_id, RunItem.status.in_(("failed", "error")))
            .all()
        )
        if not rows:
            blocked = db.query(RunItem).filter(
                RunItem.run_id == run_id, RunItem.status == "blocked"
            ).count()
            return {"bugs": 0, "case_errors": 0, "env": 0, "precondition_failed": blocked}

        bugs = 0
        for item, case, ep in rows:
            baseline = _baseline_for(db, run.project_id, case.id, run_id)
            v = classify(
                method=ep.method, path=ep.path, expected=case.expect or {},
                resp_status=item.resp_status, item_status=item.status,
                assert_detail=item.assert_detail or {}, baseline=baseline,
                case_name=case.name,
            )
            item.verdict = v["verdict"]
            item.verdict_reason = v["reason"]
            item.verdict_evidence = v["evidence"]
            item.rule_hits = v["rule_hits"]
            item.triage_version = TRIAGE_VERSION
            item.needs_review = v["needs_review"]
            if v["verdict"] == "bug":
                bugs += 1
        db.commit()

        blocked = db.query(RunItem).filter(
            RunItem.run_id == run_id, RunItem.status == "blocked"
        ).count()
        verdicts = db.query(RunItem).filter(RunItem.run_id == run_id).all()
        return {
            "bugs": bugs,
            "case_errors": sum(1 for i in verdicts if i.verdict == "case_error"),
            "env": sum(1 for i in verdicts if i.verdict == "env"),
            "precondition_failed": blocked,
            "uncertain": sum(1 for i in verdicts if i.verdict == "uncertain"),
        }
    finally:
        db.close()


def draft_phase(run_id: int, actor_id: int) -> int:
    """为判定为 bug 的失败项生成缺陷草稿，返回条数。"""
    db = SessionLocal()
    try:
        run = db.get(Run, run_id)
        rows = (
            db.query(RunItem, Case, Endpoint)
            .join(Case, Case.id == RunItem.case_id)
            .join(Endpoint, Endpoint.id == Case.endpoint_id)
            .filter(RunItem.run_id == run_id)
            .all()
        )
        # 人工改判优先：人工标为 bug 才提单；人工否决则不提单
        rows = [(it, c, e) for it, c, e in rows
                if (it.manual_verdict or it.verdict) == "bug"]
        created = 0
        for item, case, ep in rows:
            exists = db.query(Issue).filter(Issue.run_item_id == item.id).first()
            if exists:
                continue
            data = build_issue(
                run.project_id, run.id, item, case, ep,
                item.verdict, item.verdict_reason, "high", actor_id,
            )
            db.add(Issue(**data))
            created += 1
        run.status = "awaiting_confirm" if created else "done"
        run.finished_at = _now()
        db.commit()
        return created
    finally:
        db.close()


async def execute_and_analyze(run_id: int, actor_id: int) -> dict:
    """完整流程（无图版）：执行 → 归因 → 草稿。"""
    db = SessionLocal()
    try:
        run = db.get(Run, run_id)
        run.status = "running"
        db.commit()
    finally:
        db.close()

    stats = await execute_phase(run_id)
    verdicts = await triage_phase(run_id)
    drafts = draft_phase(run_id, actor_id)
    return {**stats, **verdicts, "drafts": drafts}
