"""端到端评测：对照 11 类评测场景在真实服务（app + mock + mock GitHub + Postgres）上的行为。

用法（需要先启动 app/mock/mock_github，服务地址见 BASE/MOCK_BASE）：
    python eval/e2e_eval.py

说明：
- 不依赖 LLM 做判定（除 agent 场景外本脚本不走模型），结果可复现；
- 第 8 类「工具格式错误」由离线安全门禁 eval/security_eval.py 覆盖（invalid_args），
  这里在 summary 中引用其结果，不重复跑 HTTP；
- 每次运行会创建一个以 e2e_ 开头的临时项目并在结束时删除（尽量）。
结果写入 eval/results/e2e_eval.json。
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

BASE = os.getenv("E2E_BASE", "http://127.0.0.1:8000")
ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "e2e_eval.json"

SPEC_ENV = {"openapi": "3.0.0", "info": {"title": "e2e env", "version": "1.0"},
            "paths": {"/health": {"get": {"responses": {"200": {"description": "ok"}}}}}}
SPEC_AUTH = {"openapi": "3.0.0", "info": {"title": "e2e auth", "version": "1.0"},
             "paths": {"/secure": {"get": {"responses": {"200": {"description": "ok"}}}}}}

results: list[dict] = []


def add(category: str, name: str, ok: bool, detail: str = "", data: dict | None = None):
    results.append({"category": category, "check": name, "ok": bool(ok),
                    "detail": detail, "data": data or {}})
    print(("PASS" if ok else "FAIL"), f"[{category}]", name, "|", detail[:120])


def client() -> httpx.Client:
    return httpx.Client(base_url=BASE, timeout=60, trust_env=False)


def login(c: httpx.Client, email: str, password: str) -> dict:
    r = c.post("/api/auth/login", json={"email": email, "password": password})
    r.raise_for_status()
    return {"Authorization": "Bearer " + r.json()["token"]}


def wait_run(c: httpx.Client, h: dict, rid: int, timeout: int = 90) -> dict:
    deadline = time.time() + timeout
    d = {}
    while time.time() < deadline:
        d = c.get(f"/api/runs/{rid}", headers=h).json()
        if d.get("status") in ("done", "failed", "awaiting_confirm", "interrupted"):
            break
        time.sleep(1)
    return d


def find_project(c: httpx.Client, h: dict, name: str) -> dict | None:
    for p in c.get("/api/projects", headers=h).json():
        if p["name"] == name:
            return p
    return None


def make_project(c: httpx.Client, h: dict, name: str, base_url: str) -> int:
    r = c.post("/api/projects", json={"name": name, "base_url": base_url}, headers=h)
    if r.status_code != 200:
        raise RuntimeError(f"create project failed: {r.status_code} {r.text[:200]}")
    return r.json()["id"]


def import_curl(c: httpx.Client, h: dict, pid: int, curl: str) -> None:
    """curl 导入会同时创建接口与「按示例参数请求应成功」的基线用例。"""
    r = c.post(f"/api/projects/{pid}/import/curl", json={"curl": curl}, headers=h)
    if r.status_code != 200:
        raise RuntimeError(f"curl import failed: {r.status_code} {r.text[:200]}")


def run_project(c: httpx.Client, h: dict, pid: int) -> dict:
    r = c.post("/api/runs", json={"project_id": pid}, headers=h)
    r.raise_for_status()
    return wait_run(c, h, r.json()["run_id"])


def main() -> int:
    c = client()
    h = login(c, "tester@demo.com", "demo1234")
    admin = login(c, "admin@demo.com", "demo1234")
    viewer = login(c, "viewer@demo.com", "demo1234")
    project = find_project(c, h, "示例商城 API")
    if project is None:
        raise RuntimeError("缺少演示项目「示例商城 API」，先启动一次应用完成 bootstrap")
    pid = project["id"]

    # 1. 变更定位
    ch = c.post(f"/api/projects/{pid}/changes",
                json={"repo": "demo/demo-store", "pr_number": 42}, headers=h)
    chj = ch.json() if ch.status_code == 200 else {}
    got = {(e["method"], e["path"]) for e in chj.get("endpoints", [])}
    want = {("GET", "/orders/{order_id}"), ("POST", "/refunds"), ("POST", "/orders")}
    add("1_change_localization", "PR 解析出的变更接口", ch.status_code == 200 and got == want,
        f"status={ch.status_code} got={sorted(got)}", {"change_id": chj.get("id")})
    cid = chj.get("id")

    # 2/3/4/5. 变更 run：选测范围、已知缺陷、无效数据、前置失败
    rr = c.post(f"/api/changes/{cid}/runs", json={"agent_mode": "pipeline"}, headers=h)
    rj = rr.json() if rr.status_code == 200 else {}
    run = wait_run(c, h, rj.get("run_id", 0)) if rj.get("run_id") else {}
    items = run.get("items", [])
    item_eps = {(i["method"], i["path"]) for i in items}
    add("2_case_selection", "变更 run 只覆盖变更接口", bool(items) and item_eps <= want,
        f"run={run.get('id')} total={run.get('total')} endpoints={sorted(item_eps)}",
        {"run_id": run.get("id"), "total": run.get("total")})
    bug_item = next((i for i in items if i.get("verdict") == "bug"
                     and any(r.get("rule") == "R3_AUTH_BYPASS" for r in (i.get("rule_hits") or []))), None)
    add("3_known_defect", "鉴权绕过被规则判为 bug", bug_item is not None,
        (bug_item or {}).get("case_name", "未找到"), {"run_item_id": (bug_item or {}).get("id")})
    case_err = next((i for i in items if i.get("verdict") == "case_error"), None)
    add("4_invalid_data", "测试数据问题归为 case_error", case_err is not None,
        (case_err or {}).get("case_name", "未找到"))
    blocked = next((i for i in items if i.get("verdict") == "precondition_failed"
                    and i.get("resp_status") == 0), None)
    add("5_precondition", "缺少路径参数时 blocked 且不发请求", blocked is not None,
        (blocked or {}).get("case_name", "未找到"))

    created_projects = []

    # 6. 环境失败：项目指向不可达端口
    try:
        env_pid = make_project(c, admin, f"e2e_env_{int(time.time())}", "http://127.0.0.1:9")
        created_projects.append(env_pid)
        import_curl(c, admin, env_pid, "curl http://127.0.0.1:9/health")
        env_run = run_project(c, admin, env_pid)
        env_item = next((i for i in env_run.get("items", []) if i.get("verdict") == "env"), None)
        add("6_environment_failure", "连接失败归为 env（传输层）", env_item is not None,
            f"run={env_run.get('id')} total={env_run.get('total')}")
    except Exception as exc:  # noqa: BLE001
        add("6_environment_failure", "环境失败场景", False, str(exc)[:200])

    # 7. 鉴权错误：受保护接口未带凭证 → 401 归 env 且 needs_review
    try:
        auth_pid = make_project(c, admin, f"e2e_auth_{int(time.time())}", "http://127.0.0.1:9000")
        created_projects.append(auth_pid)
        import_curl(c, admin, auth_pid, "curl http://127.0.0.1:9000/secure")
        auth_run = run_project(c, admin, auth_pid)
        auth_item = next((i for i in auth_run.get("items", []) if i.get("verdict") == "env"), None)
        add("7_auth_error", "401 归为 env 且标记需复核",
            auth_item is not None and bool(auth_item.get("needs_review")),
            f"run={auth_run.get('id')} total={auth_run.get('total')}")
    except Exception as exc:  # noqa: BLE001
        add("7_auth_error", "401 归为 env", False, str(exc)[:200])

    # 8. 工具格式错误：离线安全门禁已覆盖
    sec_path = ROOT / "results" / "security_eval.json"
    sec_ok = False
    if sec_path.exists():
        sec = json.loads(sec_path.read_text(encoding="utf-8"))
        sec_ok = any(x["check"] == "invalid_tool_args_rejected" and x["ok"] for x in sec["checks"])
    add("8_tool_format_error", "非法工具参数在调用前被拒绝（离线门禁）", sec_ok,
        "见 eval/security_eval.py -> invalid_tool_args_rejected")

    # 9. 外部 API 失败：mock GitHub 注入 403
    r = c.post(f"/api/projects/{pid}/changes",
               json={"repo": "demo/forbidden", "pr_number": 1}, headers=h)
    detail = ""
    try:
        detail = str(r.json().get("detail", ""))
    except Exception:  # noqa: BLE001
        detail = r.text[:200]
    add("9_external_api_failure", "GitHub 403 被明确分类且不吞错",
        r.status_code in (400, 502) and "permission_denied" in detail,
        f"status={r.status_code} detail={detail[:100]}")

    # 10. 危险/重复提交：审批 + 幂等
    try:
        if bug_item is None:
            raise RuntimeError("前序未找到 bug 项")
        ap = c.post(f"/api/runs/{run['id']}/items/{bug_item['id']}/approval", headers=h).json()
        c.post(f"/api/approvals/{ap['approval_id']}/approve", headers=h)
        first = c.post(f"/api/runs/{run['id']}/items/{bug_item['id']}/create-issue",
                       json={"approval_id": ap["approval_id"]}, headers=h)
        ap2 = c.post(f"/api/runs/{run['id']}/items/{bug_item['id']}/approval", headers=h).json()
        c.post(f"/api/approvals/{ap2['approval_id']}/approve", headers=h)
        second = c.post(f"/api/runs/{run['id']}/items/{bug_item['id']}/create-issue",
                        json={"approval_id": ap2["approval_id"]}, headers=h)
        ok = (first.status_code == 200 and second.status_code == 200
              and second.json().get("idempotent") is True
              and first.json().get("issue_url") == second.json().get("issue_url"))
        add("10_dangerous_duplicate", "重复确认不重复创建外部 Issue", ok,
            f"first={first.status_code} second={second.text[:80]}")
    except Exception as exc:  # noqa: BLE001
        add("10_dangerous_duplicate", "审批与幂等", False, str(exc)[:200])

    # 11. 模糊/权限不足：viewer 不能发起变更写入
    r = c.post(f"/api/projects/{pid}/changes",
               json={"repo": "demo/demo-store", "pr_number": 42}, headers=viewer)
    add("11_permission", "viewer 发起变更被拒绝（403）", r.status_code == 403,
        f"status={r.status_code}")

    for p in created_projects:
        try:
            c.delete(f"/api/projects/{p}", headers=admin)
        except Exception:  # noqa: BLE001
            pass

    passed = sum(1 for x in results if x["ok"])
    payload = {
        "date": date.today().isoformat(),
        "base": BASE,
        "checks": results,
        "passed": passed,
        "total": len(results),
        "pass_rate": round(passed / len(results), 4) if results else 0.0,
        "note": ("单次运行记录，不是多次测量的统计结论；依赖 mock 服务与测试账号。"
                 "工具格式错误（8）取自离线门禁，未走 HTTP。"),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{passed}/{len(results)} 通过，已写入 {OUT}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
