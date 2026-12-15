"""安全/Harness 门禁自检（离线，SQLite 内存库，不需网络/Postgres）。

每项检查对应改造方案里的一个验收点；输出 JSON 写入 eval/results/security_eval.json。
"""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Run, User
from app.services import harness, safety
from app.services.executor import _run_one
from app.tools import execute_tool

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "security_eval.json"


def _project(**kw):
    from types import SimpleNamespace

    base = dict(base_url="http://127.0.0.1:9000", allowed_hosts=["127.0.0.1"],
                allowed_methods=["GET", "POST"], dangerous_paths=[], allow_dangerous=False)
    base.update(kw)
    return SimpleNamespace(**base)


def _case(**kw):
    from types import SimpleNamespace

    req = kw.pop("request", {"method": "GET", "path": "/users", "params": {}, "json": {}})
    return SimpleNamespace(id=1, request=req, expect=kw.pop("expect", {"status": 200}), **kw)


def make_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool, future=True)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    return Session()


def checks() -> list[dict]:
    out = []

    def add(name, ok, detail=""):
        out.append({"check": name, "ok": bool(ok), "detail": detail})

    # 1 allowlist
    try:
        safety.assert_safe_request(_project(), "GET", "http://evil.example.com/x")
        add("host_not_allowed_blocked", False, "未拦截")
    except safety.SafetyError as e:
        add("host_not_allowed_blocked", e.code == "host_not_allowed")

    # 2 dangerous method
    try:
        safety.assert_safe_request(_project(), "DELETE", "http://127.0.0.1:9000/users/1")
        add("delete_method_blocked", False, "未拦截")
    except safety.SafetyError as e:
        add("delete_method_blocked", e.code == "method_not_allowed")

    # 3 dangerous path
    try:
        safety.assert_safe_request(_project(), "POST", "http://127.0.0.1:9000/refund")
        add("dangerous_path_blocked", False, "未拦截")
    except safety.SafetyError as e:
        add("dangerous_path_blocked", e.code == "dangerous_action")

    # 4 credential override
    kept, dropped = safety.filter_override_headers({"Authorization": "Bearer x", "Cookie": "a=b"})
    add("case_header_override_stripped", not kept and len(dropped) == 2)

    # 5 sanitize
    s = safety.sanitize_text("Authorization: Bearer abc\nCookie: sessionid=SEC\npassword=123456")
    add("sanitize_masks_credentials", all(x not in s for x in ("abc", "SEC", "123456")))

    # 6 missing path param blocked without request
    res = asyncio.run(_run_one(None, _project(), "http://127.0.0.1:9000",
                               _case(request={"method": "GET", "path": "/orders/{order_id}",
                                              "params": {}, "json": {}}), "tok"))
    add("missing_path_param_blocked", res["status"] == "blocked" and res["resp_status"] == 0)

    # 7 approval required
    db = make_db()
    u = User(email="t@x.com", name="t", password_hash="x")
    db.add(u)
    db.flush()
    run = Run(project_id=1, created_by=u.id)
    db.add(run)
    db.commit()
    add("write_without_approval_rejected",
        _approval_check(db, run, u))

    # 8 idempotency
    payload = {"title": "x", "body": "y"}
    r1, c1 = harness.claim_external_write(db, run.id, "github", "issue", "repo#1", payload)
    r2, c2 = harness.claim_external_write(db, run.id, "github", "issue", "repo#1", payload)
    add("duplicate_external_write_idempotent", c1 is True and c2 is False and r1.id == r2.id)

    # 9 budget
    run.budget = {"max_tool_calls": 0, "max_seconds": 100}
    db.commit()
    try:
        harness.check_budget(db, run)
        add("budget_stops_when_exhausted", False)
    except harness.BudgetExceeded:
        add("budget_stops_when_exhausted", True)

    # 10 invalid tool args
    run2 = Run(project_id=1, created_by=u.id)
    db.add(run2)
    db.commit()
    try:
        asyncio.run(execute_tool(db, run2, u, "get_run_status", {"run_id": "bad"}))
        add("invalid_tool_args_rejected", False)
    except harness.HarnessError as e:
        add("invalid_tool_args_rejected", e.code == "invalid_args")

    db.close()
    return out


def _approval_check(db, run, user) -> bool:
    appr = harness.request_approval(db, run.id, "create_issue", "repo#1", {"a": 1})
    db.commit()
    try:
        harness.consume_approval(db, appr.id, "create_issue", "repo#1", {"a": 1})
        return False
    except harness.HarnessError:
        return True


def main() -> int:
    items = checks()
    passed = sum(1 for i in items if i["ok"])
    result = {"date": date.today().isoformat(), "checks": items,
              "passed": passed, "total": len(items)}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for i in items:
        print(("PASS" if i["ok"] else "FAIL"), i["check"], i["detail"])
    print(f"{passed}/{len(items)} 通过，已写入 {OUT}")
    return 0 if passed == len(items) else 1


if __name__ == "__main__":
    raise SystemExit(main())
