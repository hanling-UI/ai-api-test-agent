"""Harness：工具准入、参数校验、预算、审批、幂等、trace 的统一运行时。

设计原则（与改造方案一致）：
- 安全与记录由服务端负责，模型只负责“请求某个工具”；
- 每次工具调用都落 tool_calls（参数脱敏），失败可回放；
- 写操作必须经过 approvals 且服务端校验目标+内容哈希，内容变化旧批准失效；
- 外部写操作按 run+system+内容指纹幂等，重复确认不会重复创建；
- 预算（调用次数/重试/总时长/LLM 次数）可在任意时刻阻断并说明原因。
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError

from .. import models as M

DEFAULT_BUDGET = {
    "max_tool_calls": 20,
    "max_retries": 2,
    "max_seconds": 120,
    "max_llm_calls": 8,
}


class HarnessError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class BudgetExceeded(HarnessError):
    pass


def budget_of(run) -> dict:
    b = dict(DEFAULT_BUDGET)
    if isinstance(run.budget, dict):
        b.update({k: v for k, v in run.budget.items() if k in b})
    return b


def _utc(dt):
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def elapsed_seconds(run) -> float:
    started = _utc(run.started_at) or datetime.now(timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - started).total_seconds())


def count_tool_calls(db, run_id: int) -> int:
    return db.query(M.ToolCall).filter(M.ToolCall.run_id == run_id).count()


def check_budget(db, run) -> None:
    b = budget_of(run)
    if count_tool_calls(db, run.id) >= int(b["max_tool_calls"]):
        raise BudgetExceeded(
            "tool_budget", f"工具调用次数达到上限 {b['max_tool_calls']}"
        )
    if elapsed_seconds(run) > float(b["max_seconds"]):
        raise BudgetExceeded(
            "time_budget", f"任务运行时长超过 {b['max_seconds']} 秒上限"
        )


def content_hash(payload) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def log_tool_call(db, run_id: int, tool_name: str, level: str, args: dict,
                  ok: bool = True, error_type: str = "", duration_ms: int = 0,
                  result_summary: str = "", approval_id: int | None = None):
    from . import safety

    row = M.ToolCall(
        run_id=run_id,
        tool_name=tool_name[:80],
        level=level,
        args_masked=safety.sanitize_obj(args or {}),
        result_summary=safety.sanitize_text(result_summary)[:800],
        ok=bool(ok),
        error_type=(error_type or "")[:40],
        duration_ms=int(duration_ms),
        approval_id=approval_id,
    )
    db.add(row)
    db.flush()
    return row


# ---------------------------------------------------------------------------
# 审批
# ---------------------------------------------------------------------------

def request_approval(db, run_id: int, action: str, target: str, payload) -> M.Approval:
    row = M.Approval(
        run_id=run_id,
        action=action[:40],
        target=target[:300],
        content_hash=content_hash(payload),
        status="pending",
    )
    db.add(row)
    db.flush()
    return row


def approve(db, approval_id: int, user_id: int) -> M.Approval:
    row = db.get(M.Approval, approval_id)
    if row is None:
        raise HarnessError("approval_not_found", "审批记录不存在")
    if row.status != "pending":
        raise HarnessError("approval_state", f"审批当前状态为 {row.status}，不能再次批准")
    row.status = "approved"
    row.approved_by = user_id
    row.approved_at = datetime.now(timezone.utc)
    db.flush()
    return row


def reject(db, approval_id: int, user_id: int) -> M.Approval:
    row = db.get(M.Approval, approval_id)
    if row is None:
        raise HarnessError("approval_not_found", "审批记录不存在")
    if row.status != "pending":
        raise HarnessError("approval_state", f"审批当前状态为 {row.status}，不能驳回")
    row.status = "rejected"
    row.approved_by = user_id
    row.approved_at = datetime.now(timezone.utc)
    db.flush()
    return row


def consume_approval(db, approval_id: int, action: str, target: str, payload) -> M.Approval:
    """校验批准仍然匹配当前动作/目标/内容（内容变了旧批准失效），并一次性消费。"""
    row = db.get(M.Approval, approval_id)
    if row is None:
        raise HarnessError("approval_not_found", "审批记录不存在")
    if row.status != "approved":
        raise HarnessError(
            "approval_required",
            f"写操作需要人工批准（当前审批状态：{row.status}），未执行",
        )
    if row.action != action or row.target != target:
        raise HarnessError("approval_mismatch", "批准的 action/target 与本次动作不一致，旧批准失效")
    if row.content_hash != content_hash(payload):
        raise HarnessError("approval_content_changed", "批准后内容发生变化，旧批准失效，需要重新确认")
    row.status = "consumed"
    db.flush()
    return row


# ---------------------------------------------------------------------------
# 外部写幂等
# ---------------------------------------------------------------------------

def claim_external_write(db, run_id: int, system: str, kind: str, target: str,
                         payload) -> tuple[M.ExternalWrite, bool]:
    """占位幂等键。返回 (记录, 是否新建)。已存在则返回旧记录，不重复写。"""
    ch = content_hash(payload)
    row = db.query(M.ExternalWrite).filter(
        M.ExternalWrite.run_id == run_id,
        M.ExternalWrite.system == system,
        M.ExternalWrite.content_hash == ch,
    ).first()
    if row is not None:
        return row, False
    key = f"{run_id}:{system}:{ch[:16]}"
    row = M.ExternalWrite(
        run_id=run_id, system=system, kind=kind, target=target[:300],
        content_hash=ch, idempotency_key=key, status="pending",
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        row = db.query(M.ExternalWrite).filter(M.ExternalWrite.idempotency_key == key).first()
        if row is None:
            raise
        return row, False
    return row, True


# ---------------------------------------------------------------------------
# 状态恢复：启动时把“running 但已无进程”的旧任务标成 interrupted
# ---------------------------------------------------------------------------

def recover_interrupted_runs(db, older_than_seconds: int = 900) -> int:
    cutoff = datetime.now(timezone.utc).timestamp() - older_than_seconds
    rows = db.query(M.Run).filter(M.Run.status == "running").all()
    changed = 0
    for r in rows:
        started = _utc(r.started_at)
        if started and started.timestamp() < cutoff:
            r.status = "interrupted"
            changed += 1
    if changed:
        db.commit()
    return changed


class Stopwatch:
    def __enter__(self):
        self._t = time.perf_counter()
        return self

    def __exit__(self, *exc):
        self.ms = int((time.perf_counter() - self._t) * 1000)
        return False
