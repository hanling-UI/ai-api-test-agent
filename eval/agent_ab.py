"""单 Agent 与候选多 Agent 的同条件对照（阶段 F 要求；只用真实 API，不伪造结果）。

条件：
- 同一模型（应用中 agent 模式使用 LLM_FAST）、同一任务（PR #42 的变更回归）、同一预算
  （max_tool_calls/max_llm_calls/max_seconds 完全一致）、同一项目与同一 mock 服务；
- 两种模式重复 N 次（默认 3），交替顺序以减少时间漂移。

记录与指标（定义写在代码里）：
- completion：run.status=done 且 trace 中存在成功的 run_regression 调用；
- known_bug_drafted：本次 run 新增的缺陷草稿中，包含已知缺陷用例「未带凭证读取订单…」；
- summary_mentions_known：summary 提到「未带凭证 / 鉴权 / 401」之一（仅作为启发式质量信号）；
- grounded：completion 且（known_bug_drafted 或 summary_mentions_known）；
- 成本代理：LLM 调用次数、工具调用次数、耗时。

决策规则（预先写死，避免事后改口径）：
多 Agent 只有在 grounded_rate > 单 Agent、completion_rate >= 单 Agent、平均时延不超过
单 Agent 的 1.5 倍、平均工具调用次数不超过单 Agent 的 1.5 倍时才采用；否则保留单 Agent。
"""
from __future__ import annotations

import json
import os
import time
from datetime import date
from pathlib import Path

import httpx

BASE = os.getenv("AB_BASE", "http://127.0.0.1:8000")
ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "agent_ab.json"
ITERATIONS = int(os.getenv("AB_ITERATIONS", "3"))
BUDGET = {"max_tool_calls": 10, "max_llm_calls": 6, "max_seconds": 240}
KNOWN_CASE = "未带凭证读取订单"
MODES = ["agent", "multi"]  # agent=单 Agent 基线，multi=候选多 Agent


def login(c: httpx.Client) -> dict:
    r = c.post("/api/auth/login", json={"email": "tester@demo.com", "password": "demo1234"})
    r.raise_for_status()
    return {"Authorization": "Bearer " + r.json()["token"]}


def wait_run(c: httpx.Client, h: dict, rid: int, timeout: int = 300) -> tuple[dict, float]:
    t0 = time.time()
    d = {}
    while time.time() - t0 < timeout:
        d = c.get(f"/api/runs/{rid}", headers=h).json()
        if d.get("status") in ("done", "failed", "awaiting_confirm", "interrupted"):
            break
        time.sleep(2)
    return d, round(time.time() - t0, 2)


def main() -> int:
    c = httpx.Client(base_url=BASE, timeout=60, trust_env=False)
    h = login(c)
    projects = c.get("/api/projects", headers=h).json()
    project = next((p for p in projects if p["name"] == "示例商城 API"), None)
    if project is None:
        raise RuntimeError("未找到演示项目，先启动应用完成 bootstrap")
    pid = project["id"]
    ch = c.post(f"/api/projects/{pid}/changes",
                json={"repo": "demo/demo-store", "pr_number": 42}, headers=h)
    ch.raise_for_status()
    cid = ch.json()["id"]

    rows = []
    for it in range(ITERATIONS):
        order = MODES if it % 2 == 0 else list(reversed(MODES))
        for mode in order:
            before = {i["id"] for i in c.get(f"/api/projects/{pid}/issues", headers=h).json()}
            t_start = time.time()
            r = c.post(f"/api/changes/{cid}/runs",
                       json={"agent_mode": mode, "budget": BUDGET}, headers=h)
            r.raise_for_status()
            rid = r.json()["run_id"]
            d, wall = wait_run(c, h, rid)
            trace = c.get(f"/api/runs/{rid}/trace", headers=h).json()
            tcs = trace.get("tool_calls") or []
            after = c.get(f"/api/projects/{pid}/issues", headers=h).json()
            new_issues = [i for i in after if i["id"] not in before]
            known_new = any(KNOWN_CASE in (i.get("title") or "") for i in new_issues)
            summary = d.get("summary") or ""
            mentions = any(k in summary for k in ("未带凭证", "鉴权", "401"))
            regression_ran = any(t["tool_name"] == "run_regression" and t["ok"] for t in tcs)
            completion = d.get("status") == "done" and regression_ran
            row = {
                "iteration": it + 1, "mode": mode, "run_id": rid,
                "status": d.get("status"), "degraded": bool(d.get("degraded")),
                "llm_calls": d.get("llm_calls") or 0,
                "tool_calls": len(tcs),
                "failed_tool_calls": sum(1 for t in tcs if not t["ok"]),
                "regression_ran": regression_ran,
                "known_bug_drafted": known_new,
                "summary_mentions_known": mentions,
                "new_issue_count": len(new_issues),
                "completion": completion,
                "grounded": bool(completion and (known_new or mentions)),
                "summary_len": len(summary),
                "wall_seconds": round(time.time() - t_start, 2),
                "summary": summary[:600],
            }
            rows.append(row)
            print(f"iter {it+1} {mode}: status={row['status']} completion={row['completion']} "
                  f"grounded={row['grounded']} known_draft={known_new} llm={row['llm_calls']} "
                  f"tools={row['tool_calls']} wall={row['wall_seconds']}s")

    def agg(mode: str) -> dict:
        rs = [r for r in rows if r["mode"] == mode]
        n = len(rs)
        if not n:
            return {"n": 0}
        def avg(key):
            return round(sum(r[key] for r in rs) / n, 3)
        return {
            "n": n,
            "completion_rate": avg("completion"),
            "grounded_rate": avg("grounded"),
            "known_bug_draft_rate": avg("known_bug_drafted"),
            "degraded_rate": avg("degraded"),
            "avg_llm_calls": avg("llm_calls"),
            "avg_tool_calls": avg("tool_calls"),
            "avg_failed_tool_calls": avg("failed_tool_calls"),
            "avg_wall_seconds": avg("wall_seconds"),
        }

    single = agg("agent")
    multi = agg("multi")
    adopt = False
    reasons = []
    if not (single.get("n") and multi.get("n")):
        reasons.append("缺少某一模式的样本")
    else:
        if not (multi["grounded_rate"] > single["grounded_rate"]):
            reasons.append("grounded_rate 未高于单 Agent")
        if not (multi["completion_rate"] >= single["completion_rate"]):
            reasons.append("completion_rate 低于单 Agent")
        if multi["avg_wall_seconds"] > single["avg_wall_seconds"] * 1.5:
            reasons.append("平均时延超过单 Agent 的 1.5 倍")
        if multi["avg_tool_calls"] > single["avg_tool_calls"] * 1.5:
            reasons.append("平均工具调用超过单 Agent 的 1.5 倍")
        if not reasons:
            adopt = True
            reasons.append("满足全部预设采用条件")
    payload = {
        "date": date.today().isoformat(),
        "base": BASE,
        "iterations": ITERATIONS,
        "budget": BUDGET,
        "known_case": KNOWN_CASE,
        "mode_meaning": {"agent": "单 Agent（受限工具循环）", "multi": "候选多 Agent（变更分析 worker + 失败审查 worker + 受控编排器）"},
        "aggregate": {"single_agent": single, "multi_agent": multi},
        "decision": {"adopt_multi_agent": adopt, "reasons": reasons,
                     "rule": "grounded_rate 更高；completion_rate 不低于基线；时延/工具调用增幅均不超过 1.5x"},
        "rows": rows,
        "note": ("单次/少量重复的工程对照，样本小（每次 N 次）不是统计显著性结论；"
                 "LLM 输出有随机性，质量信号采用已知缺陷草稿与 summary 关键词两种启发式。"),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("aggregate:", json.dumps(payload["aggregate"], ensure_ascii=False))
    print("decision:", json.dumps(payload["decision"], ensure_ascii=False))
    print("wrote", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
