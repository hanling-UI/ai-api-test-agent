"""Keep execution state independent of the model's context window."""
import json
from datetime import datetime, timezone

from ..models import Change, RegressionLink, Run
from ..services import harness, safety


def tool_message(result, limit=4000):
    """Bound the serialized message, never slice serialized JSON."""
    def encode(obj):
        return json.dumps(obj, ensure_ascii=False, default=str, separators=(",", ":"))

    data = safety.sanitize_obj(result)
    raw = encode(data)
    if len(raw) <= limit:
        return raw
    out = {"truncated": True}
    for key in ("run_id", "count", "has_more", "stats", "error", "project_id", "commit_sha", "review_reasons"):
        if key in data and len(encode({**out, key: data[key]})) <= limit // 2:
            out[key] = data[key]
    for key in ("items", "cases", "endpoints", "sample"):
        if not isinstance(data.get(key), list):
            continue
        out[key] = []
        out["omitted"] = len(data[key])
        for item in data[key]:
            row = {k: v[:128] if isinstance(v, str) else v for k, v in item.items()
                   if k in ("run_item_id", "case_id", "method", "path", "status", "verdict",
                            "resp_status", "reason", "change_type", "name", "diff_summary")}
            if len(encode(out)) + len(encode(row)) + 2 > limit:
                break
            out[key].append(row)
            out["omitted"] -= 1
        break
    return encode(out)


def has_bug(name, result):
    if name == "run_regression":
        return (result.get("stats") or {}).get("bugs", 0) > 0
    return name == "get_failure_evidence" and any(
        item.get("verdict") == "bug" for item in result.get("items", []))


def finish(db, run, summary):
    link = db.get(RegressionLink, run.id)
    child = db.get(Run, link.child_id, populate_existing=True) if link else None
    if child and child.status in ("done", "awaiting_confirm"):
        run.status = child.status
        run.total, run.passed, run.failed = child.total, child.passed, child.failed
        run.duration_ms = child.duration_ms
        summary = f"回归 #{child.id} · " + (summary if child.total else "未执行用例，需人工复核")
    else:
        run.status = "interrupted"
        summary = (f"回归 #{child.id} 结果未确认" if child else "未完成回归") + "，需人工复核。" + (summary if run.degraded else "")
    change = db.get(Change, run.change_id) if run.change_id else None
    if change and change.status == "needs_review":
        summary = "变更范围待复核，统计仅覆盖已执行项。" + summary
    run.summary = safety.sanitize_text(summary)[:4000]
    run.finished_at = datetime.now(timezone.utc)
    db.commit()


async def recover(db, run, user, exc, allow_dispatch=True):
    """Fallback only before dispatch. A claimed but unfinished run must be reconciled."""
    from ..tools import execute_tool

    db.rollback()
    run.degraded = True
    reason = f"模型降级（{type(exc).__name__}）"
    if not allow_dispatch:
        reason += "，未授权执行回归"
    elif db.get(RegressionLink, run.id) is None:
        try:
            await execute_tool(db, run, user, "run_regression", {})
            reason += "，改用确定性执行"
        except harness.HarnessError as err:
            reason += f"，{err.code}"
    else:
        reason += "，沿用已有回归记录，不重复发送请求"
    run.degraded = True
    finish(db, run, reason)
