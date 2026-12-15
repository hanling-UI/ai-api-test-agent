"""从真实数据库汇总评测指标（定义写在代码里，避免事后换口径）。

指标定义：
- 任务完成率 = status in (done, awaiting_confirm) 的 run / 全部已结束 run（排除 pending/running）
- 人工改判率 = 有 manual_verdict 的 run_item / 被判为 failed/blocked 的 run_item
- 需复核率   = needs_review=true 的 run_item / 有 verdict 的 run_item
- 归因分布   = verdict 计数（bug/case_error/env/precondition_failed/uncertain）
- 变更接口覆盖率（单次变更）= 在项目里能匹配到 Endpoint 的变更接口 / 全部变更接口
- 延迟 P50/P95 = 已结束 run 的 duration_ms 分位数
- 工具调用   = tool_calls 总数 / agent 模式 run 数（均值）
输出：eval/results/metrics_report.json（单次快照，不是统计检验）
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "metrics_report.json"
DB = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:5433/postgres")
if DB.startswith("postgresql+psycopg://"):
    DB = DB.replace("postgresql+psycopg://", "postgresql://", 1)


def pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    k = (len(values) - 1) * p
    f = int(k)
    c = min(f + 1, len(values) - 1)
    return round(values[f] + (values[c] - values[f]) * (k - f), 1)


def main() -> int:
    conn = psycopg.connect(DB)
    cur = conn.cursor()

    cur.execute("select status, count(*) from runs group by status")
    run_status = dict(cur.fetchall())
    cur.execute("select duration_ms from runs where status in ('done','awaiting_confirm','failed') and duration_ms is not null")
    durations = [float(r[0]) for r in cur.fetchall()]

    cur.execute("select verdict, count(*) from run_items group by verdict")
    verdicts = {k or "(empty)": v for k, v in cur.fetchall()}
    cur.execute("select count(*) from run_items where needs_review = true")
    needs_review = cur.fetchone()[0]
    cur.execute("select count(*) from run_items where verdict is not null and verdict <> ''")
    with_verdict = cur.fetchone()[0]
    cur.execute("select count(*) from run_items where manual_verdict <> ''")
    manual = cur.fetchone()[0]
    cur.execute("select count(*) from run_items where status in ('failed','blocked')")
    failed_or_blocked = cur.fetchone()[0]
    cur.execute("select count(*) from run_items where status = 'blocked'")
    blocked = cur.fetchone()[0]

    # 变更接口覆盖率（按项目累计）
    cur.execute("""
        select c.id, count(ce.id) as total,
               sum(case when ce.endpoint_id is not null then 1 else 0 end) as matched
        from changes c left join change_endpoints ce on ce.change_id = c.id
        group by c.id order by c.id
    """)
    coverage = []
    for cid, total, matched in cur.fetchall():
        coverage.append({"change_id": cid, "endpoints": total,
                         "matched": matched or 0,
                         "coverage": round((matched or 0) / total, 4) if total else None})

    cur.execute("select count(*) from runs where agent_mode = 'agent'")
    agent_runs = cur.fetchone()[0]
    cur.execute("select count(*) from runs where agent_mode = 'multi'")
    multi_runs = cur.fetchone()[0]
    cur.execute("select count(*) from tool_calls t join runs r on r.id=t.run_id where r.agent_mode='agent'")
    agent_tool_calls = cur.fetchone()[0]
    cur.execute("select count(*) from tool_calls t join runs r on r.id=t.run_id where r.agent_mode='multi'")
    multi_tool_calls = cur.fetchone()[0]
    cur.execute("select count(*) from approvals")
    approvals = cur.fetchone()[0]
    cur.execute("select count(*) from external_writes where status = 'created'")
    ext_created = cur.fetchone()[0]

    cur.execute("select count(*) from runs")
    runs_total = cur.fetchone()[0]
    finished = run_status.get("done", 0) + run_status.get("awaiting_confirm", 0) + run_status.get("failed", 0) + run_status.get("interrupted", 0)
    completed = run_status.get("done", 0) + run_status.get("awaiting_confirm", 0)

    report = {
        "date": date.today().isoformat(),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "database": DB.split("@")[-1],
        "runs": {"total": runs_total, "by_status": run_status,
                 "completion_rate": round(completed / finished, 4) if finished else None,
                 "duration_ms_p50": pct(durations, 0.5),
                 "duration_ms_p95": pct(durations, 0.95),
                 "duration_samples": len(durations)},
        "run_items": {
            "by_verdict": verdicts,
            "needs_review_rate": round(needs_review / with_verdict, 4) if with_verdict else None,
            "manual_override_rate": round(manual / failed_or_blocked, 4) if failed_or_blocked else None,
            "manual_overrides": manual,
            "blocked": blocked,
        },
        "changes_coverage": coverage,
        "agent": {
            "agent_runs": agent_runs, "agent_tool_calls": agent_tool_calls,
            "tool_calls_per_agent_run": round(agent_tool_calls / agent_runs, 2) if agent_runs else None,
            "multi_runs": multi_runs, "multi_tool_calls": multi_tool_calls,
            "tool_calls_per_multi_run": round(multi_tool_calls / multi_runs, 2) if multi_runs else None,
        },
        "external_writes": {"approvals": approvals, "created": ext_created},
        "note": "单次数据库快照，包含开发过程中产生的测试 run；不是受控实验的统计结论。",
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
