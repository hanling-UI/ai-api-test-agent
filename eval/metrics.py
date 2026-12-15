"""Evaluate a run against the three explicitly planted mock API bugs.

Usage: python eval/metrics.py [run_id]

False-positive rate is intentionally not inferred from rule verdicts. It needs
human-adjudicated labels, which this project's database does not currently
store. The script therefore reports it as unavailable instead of hard-coding
zero.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func

from app.db import SessionLocal
from app.models import Case, Endpoint, Issue, Project, Run, RunItem

PLANTED_BUGS = {"missing_user_name", "order_auth_bypass", "negative_user_page"}


def planted_bug_key(item, case, endpoint) -> str | None:
    """Return the known mock bug exercised by this request, if any.

    Ground truth comes from mock_server/main.py and app/fixtures.py. Matching
    the request shape, rather than the model-generated case name, also works
    when the same bug is found by an LLM-generated test.
    """
    request = item.request or {}
    case_request = case.request or {}
    params = request.get("params") or {}
    body = request.get("json") or {}
    expected = case.expect or {}
    method = (endpoint.method or "").upper()
    path = endpoint.path or ""

    if (method == "POST" and path == "/users"
            and not body.get("name")
            and int(expected.get("status", 0)) in (400, 422)):
        return "missing_user_name"

    if (method == "GET" and path == "/orders/{order_id}"
            and bool(case_request.get("auth_bypass"))
            and int(expected.get("status", 0)) == 401):
        return "order_auth_bypass"

    try:
        page = int(params.get("page", 1))
    except (TypeError, ValueError):
        page = 1
    if (method == "GET" and path == "/users" and page < 1
            and int(expected.get("status", 0)) in (400, 422)):
        return "negative_user_page"

    return None


def detected_seed_bugs(rows) -> set[str]:
    """Return distinct known seeded bugs actually detected by the rules."""
    found = set()
    for item, case, endpoint in rows:
        key = planted_bug_key(item, case, endpoint)
        if key is None or item.verdict != "bug":
            continue
        status = int(item.resp_status or 0)
        if ((key == "missing_user_name" and status >= 500)
                or (key == "order_auth_bypass" and status == 200)
                or (key == "negative_user_page" and status >= 500)):
            found.add(key)
    return found


def main() -> None:
    db = SessionLocal()
    try:
        if len(sys.argv) > 1:
            run = db.get(Run, int(sys.argv[1]))
        else:
            run = db.query(Run).order_by(Run.id.desc()).first()
        if run is None:
            print("没有跑批记录，先跑一次")
            return
        project = db.get(Project, run.project_id)

        rows = (
            db.query(RunItem, Case, Endpoint)
            .join(Case, Case.id == RunItem.case_id)
            .join(Endpoint, Endpoint.id == Case.endpoint_id)
            .filter(RunItem.run_id == run.id)
            .all()
        )
        items = [item for item, _case, _endpoint in rows]
        bugs = [item for item in items if item.verdict == "bug"]
        case_errors = [item for item in items if item.verdict == "case_error"]
        env_errors = [item for item in items if item.verdict == "env"]
        issues = db.query(Issue).filter(Issue.run_id == run.id).all()

        print(f"跑批 #{run.id}｜用例 {run.total}｜通过 {run.passed}｜失败 {run.failed}｜耗时 {run.duration_ms}ms")
        print(f"项目：{project.name if project else '未知'}")
        print(f"规则归因：bug 候选 {len(bugs)} / 用例错误 {len(case_errors)} / 环境错误 {len(env_errors)}")
        print(f"缺陷草稿：{len(issues)}")

        if project and project.name == "示例商城 API":
            detected = detected_seed_bugs(rows)
            recall = len(detected) / len(PLANTED_BUGS) * 100
            print(f"已知预埋缺陷检出：{len(detected)}/{len(PLANTED_BUGS)}（{recall:.0f}%）")
        else:
            print("已知预埋缺陷检出：N/A（当前项目不是内置示例商城基准）")
        print("人工复核误报率：不可计算（当前没有保存逐条人工判定标签）")
        print("失败中的用例错误占比："
              f"{len(case_errors) / run.failed * 100:.1f}%" if run.failed else "失败中的用例错误占比：N/A（无失败）")

        covered = db.query(func.count(func.distinct(RunItem.case_id))).filter(
            RunItem.run_id == run.id
        ).scalar() or 0
        print(f"已执行用例覆盖：{covered}/{run.total}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
