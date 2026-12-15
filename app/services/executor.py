"""执行引擎：并发跑用例、断言、记录 trace。

改造点（阶段 A/B）：
- 发送前做安全校验：目标主机 allowlist、方法策略、危险动作、凭证隔离；
- 用例提供的认证类请求头不会被采纳（凭证只能来自项目配置）；
- 落库的请求/响应/trace 全部经过 safety.sanitize；
- 路径参数不再静默填 1：缺失即阻断（status=blocked，verdict=precondition_failed），不发请求；
- 显式依赖（case_dependencies）：按拓扑层执行，从上游响应按 JSONPath 提取变量，
  变量来源写入 run_variables；上游失败/取不到变量时下游 blocked，不发送请求。
"""
import asyncio
import re
import time
from collections import defaultdict

import httpx
from sqlalchemy.orm import Session

from ..models import (
    Case, CaseDependency, ChangeEndpoint, Endpoint, Run, RunItem, RunVariable,
)
from . import safety

CONCURRENCY = 5
TIMEOUT = 10.0


# ---------------------------------------------------------------------------
# 路径参数与变量
# ---------------------------------------------------------------------------

def _extract_path_params(path: str) -> list[str]:
    return re.findall(r"\{([^}]+)\}", path or "")


def _fill_path(path: str, params: dict) -> tuple[str, list[str]]:
    """只替换 params 里真实提供的占位符，返回 (路径, 缺失的参数名列表)。

    不再把缺失的占位符静默填成 1（那会制造假 404 和错误归因）。
    """
    missing = []
    for key in _extract_path_params(path):
        if key not in params:
            missing.append(key)
            continue
        path = path.replace("{" + key + "}", str(params[key]))
    return path, missing


def _extract_json_path(data, path: str):
    """从 JSON 中提取变量。支持 $.id / id / $.items[0].id。

    返回 (是否找到, 值)。不抛异常，找不到就返回 (False, None)。
    """
    if not path or path in ("$",):
        return True, data
    p = path[1:] if path.startswith("$") else path
    p = p[1:] if p.startswith(".") else p
    cur = data
    for token in [t for t in p.split(".") if t]:
        m = re.fullmatch(r"([^\[\]]+)((?:\[\d+\])*)", token)
        if not m:
            return False, None
        key, idx_part = m.group(1), m.group(2)
        if not isinstance(cur, dict) or key not in cur:
            return False, None
        cur = cur[key]
        for idx in re.findall(r"\[(\d+)\]", idx_part):
            i = int(idx)
            if not isinstance(cur, list) or i >= len(cur):
                return False, None
            cur = cur[i]
    return True, cur


# ---------------------------------------------------------------------------
# 断言
# ---------------------------------------------------------------------------

def _assert(resp: httpx.Response, expect: dict, elapsed_ms: int) -> tuple[bool, dict]:
    detail = {"checks": [], "ok": True}
    want_status = int(expect.get("status", 200))
    got = resp.status_code
    # 400/422 都属于“参数不合法”，框架选哪个不代表接口有 bug，等价处理
    ok = got == want_status or ({want_status, got} <= {400, 422})
    detail["checks"].append(
        {"name": "status", "expected": want_status, "actual": got, "ok": ok}
    )
    detail["ok"] &= ok

    body: dict | list | None = None
    try:
        body = resp.json()
    except Exception:  # noqa: BLE001
        body = None

    json_has = expect.get("json_has") or {}
    if json_has and isinstance(body, dict):
        for key, val in json_has.items():
            hit = key in body and (val in (None, "") or body.get(key) == val)
            detail["checks"].append(
                {"name": f"field:{key}", "expected": val, "actual": body.get(key), "ok": hit}
            )
            detail["ok"] &= hit
    elif json_has and not isinstance(body, dict):
        detail["checks"].append(
            {"name": "json_body", "expected": "object", "actual": type(body).__name__, "ok": False}
        )
        detail["ok"] = False

    max_ms = int(expect.get("max_ms") or 0)
    if max_ms:
        ok_ms = elapsed_ms <= max_ms
        detail["checks"].append(
            {"name": "elapsed_ms", "expected": f"<={max_ms}", "actual": elapsed_ms, "ok": ok_ms}
        )
        detail["ok"] &= ok_ms

    return bool(detail["ok"]), detail


def _blocked_result(case: Case, method: str, url: str, code: str, message: str) -> dict:
    """安全检查 / 前置依赖未满足：不发请求、不算服务缺陷。"""
    return {
        "case_id": case.id,
        "status": "blocked",
        "request": {
            "method": method,
            "url": safety.sanitize_text(url),
            "params": None,
            "json": {},
            "headers": {},
        },
        "resp_status": 0,
        "resp_body": "",
        "elapsed_ms": 0,
        "assert_detail": {
            "ok": False,
            "checks": [{"name": "precondition", "ok": False, "code": code, "reason": message}],
            "blocked": True,
            "code": code,
        },
        "verdict": "precondition_failed",
        "verdict_reason": message,
        "verdict_evidence": [{"layer": "precondition", "code": code, "detail": message}],
        "rule_hits": [{"rule": "R0_PRECONDITION", "inputs": {"code": code}, "detail": message}],
        "triage_version": "v2-layered",
    }


# ---------------------------------------------------------------------------
# 单条执行
# ---------------------------------------------------------------------------

async def _run_one(
    client: httpx.AsyncClient,
    project,
    base_url: str,
    case: Case,
    default_token: str,
    extra_headers: dict | None = None,
    run_vars: dict | None = None,
) -> dict:
    req = case.request or {}
    method = (req.get("method") or "GET").upper()
    params = dict(req.get("params") or {})
    if run_vars:
        for name, val in run_vars.items():
            params.setdefault(name, val)

    path, missing = _fill_path(req.get("path") or "/", params)
    if missing:
        return _blocked_result(
            case, method, f"{base_url}{path}", "missing_path_params",
            f"路径参数缺失：{missing}（不发送请求，不记为接口缺陷）",
        )
    url = base_url.rstrip("/") + path

    try:
        safety.assert_safe_request(project, method, url)
    except safety.SafetyError as exc:
        return _blocked_result(case, method, url, exc.code, exc.message)

    headers = dict(extra_headers or {})
    # case 里带 auth_bypass=true 表示“故意不带凭证”，用于鉴权绕过测试
    bypass = bool(req.get("auth_bypass"))
    case_headers, dropped = safety.filter_override_headers(req.get("headers") or {})
    headers.update(case_headers)
    if default_token and not bypass and "authorization" not in {k.lower() for k in headers}:
        headers["Authorization"] = f"Bearer {default_token}"

    body = req.get("json") or {}
    started = time.perf_counter()
    try:
        resp = await client.request(
            method,
            url,
            params=params or None,
            json=body if method in {"POST", "PUT", "PATCH"} and body else None,
            headers=headers,
        )
        elapsed = int((time.perf_counter() - started) * 1000)
        ok, detail = _assert(resp, case.expect or {}, elapsed)
        try:
            raw_json = resp.json()
        except Exception:  # noqa: BLE001
            raw_json = None
        return {
            "case_id": case.id,
            "status": "passed" if ok else "failed",
            "request": {
                "method": method,
                "url": safety.sanitize_text(url),
                "params": safety.sanitize_obj(params) if params else None,
                "json": safety.sanitize_obj(body),
                "headers": safety.sanitize_headers(headers),
                "dropped_override_headers": dropped,
            },
            "resp_status": resp.status_code,
            "resp_body": safety.sanitize_text(resp.text[:4000]),
            "elapsed_ms": elapsed,
            "assert_detail": detail,
            "_resp_json": raw_json,
        }
    except Exception as exc:  # noqa: BLE001
        elapsed = int((time.perf_counter() - started) * 1000)
        return {
            "case_id": case.id,
            "status": "error",
            "request": {
                "method": method,
                "url": safety.sanitize_text(url),
                "params": safety.sanitize_obj(params) if params else None,
                "json": safety.sanitize_obj(body),
            },
            "resp_status": 0,
            "resp_body": safety.sanitize_text(f"{type(exc).__name__}: {exc}"),
            "elapsed_ms": elapsed,
            "assert_detail": {"ok": False, "checks": [{"name": "request", "ok": False}]},
        }


def _persist(db: Session, run: Run, res: dict) -> RunItem:
    item = RunItem(
        run_id=run.id,
        case_id=res["case_id"],
        status=res["status"],
        request=res["request"],
        resp_status=res["resp_status"],
        resp_body=res["resp_body"],
        elapsed_ms=res["elapsed_ms"],
        assert_detail=res["assert_detail"],
        verdict=res.get("verdict", ""),
        verdict_reason=res.get("verdict_reason", ""),
        verdict_evidence=res.get("verdict_evidence", []) or [],
        rule_hits=res.get("rule_hits", []) or [],
        triage_version=res.get("triage_version", "v1"),
    )
    db.add(item)
    db.flush()
    return item


def _dep_levels(case_ids: set[int], deps: list[CaseDependency]):
    """按依赖关系分层。返回 (levels, cycle_case_ids, orphan_dep_notes)。"""
    indeg = {cid: 0 for cid in case_ids}
    for d in deps:
        if d.source_case_id in case_ids and d.case_id in case_ids and d.source_case_id != d.case_id:
            indeg[d.case_id] += 1
    levels = []
    remaining = set(case_ids)
    while remaining:
        ready = sorted(cid for cid in remaining if indeg[cid] == 0)
        if not ready:
            break
        levels.append(ready)
        for cid in ready:
            remaining.remove(cid)
        for d in deps:
            if d.source_case_id in ready and d.case_id in remaining:
                indeg[d.case_id] -= 1
    return levels, remaining


async def execute_run(
    db: Session, run: Run, project, default_token: str = "",
    extra_headers: dict | None = None,
) -> list[dict]:
    """执行 run 关联项目的所有启用用例（含依赖链），写入 run_items/run_variables。"""
    q = (
        db.query(Case)
        .join(Endpoint, Endpoint.id == Case.endpoint_id)
        .filter(Endpoint.project_id == run.project_id, Case.enabled.is_(True))
    )
    # 若 run 绑定了变更，只跑该变更涉及的接口的用例
    if getattr(run, "change_id", None):
        changed = [
            ce.endpoint_id for ce in db.query(ChangeEndpoint).filter(
                ChangeEndpoint.change_id == run.change_id).all()
            if ce.endpoint_id is not None
        ]
        q = q.filter(Endpoint.id.in_(changed)) if changed else q.filter(Endpoint.id == -1)
    cases = q.all()
    case_by_id = {c.id: c for c in cases}
    case_ids = set(case_by_id)
    deps = (
        db.query(CaseDependency)
        .filter(CaseDependency.case_id.in_(case_ids) | CaseDependency.source_case_id.in_(case_ids))
        .all()
    ) if case_ids else []
    deps_by_case: dict[int, list[CaseDependency]] = defaultdict(list)
    for d in deps:
        deps_by_case[d.case_id].append(d)

    levels, cycle_ids = _dep_levels(case_ids, deps)

    results_by_case: dict[int, dict] = {}
    run_item_by_case: dict[int, RunItem] = {}
    all_results: list[dict] = []
    sem = asyncio.Semaphore(CONCURRENCY)

    def note_variables(res: dict, item: RunItem, case: Case) -> None:
        """记录该用例作为上游产生的变量（来源可追溯）。"""
        for d in deps:
            if d.source_case_id != case.id:
                continue
            found, val = _extract_json_path(res.get("_resp_json"), d.json_path)
            ok = found and not isinstance(val, (dict, list))
            db.add(RunVariable(
                run_id=run.id,
                name=d.var_name,
                value_masked=safety.sanitize_text(str(val))[:400] if found else "",
                value_type=type(val).__name__ if found else "",
                source_run_item_id=item.id,
                source_case_id=case.id,
                json_path=d.json_path,
                status="resolved" if ok else "missing",
            ))

    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, trust_env=False) as client:

        async def run_case(case: Case) -> None:
            # 依赖解析：上游必须已成功执行，且能提取到变量
            dep_list = deps_by_case.get(case.id, [])
            resolved = {}
            problems = []
            for d in dep_list:
                src = results_by_case.get(d.source_case_id)
                if src is None:
                    if d.source_case_id not in case_by_id:
                        problems.append(f"前置用例 {d.source_case_id} 不存在或未启用")
                    else:
                        problems.append(f"前置用例 {d.source_case_id} 未执行")
                    continue
                if src["status"] != "passed":
                    problems.append(
                        f"前置步骤 {d.source_case_id} 状态为 {src['status']}，无法提供变量 {d.var_name}"
                    )
                    continue
                found, val = _extract_json_path(src.get("_resp_json"), d.json_path)
                if not found:
                    problems.append(f"从用例 {d.source_case_id} 的 {d.json_path} 提取 {d.var_name} 失败")
                    continue
                if isinstance(val, (dict, list)):
                    problems.append(f"变量 {d.var_name} 类型为 {type(val).__name__}，不能注入请求")
                    continue
                resolved[d.var_name] = val

            if problems:
                req = case.request or {}
                method = (req.get("method") or "GET").upper()
                url = project.base_url.rstrip("/") + (req.get("path") or "/")
                res = _blocked_result(case, method, url, "dependency_failed", "；".join(problems))
            else:
                req = case.request or {}
                method = (req.get("method") or "GET").upper()
                path, _ = _fill_path(req.get("path") or "/", dict(req.get("params") or {}))
                url = project.base_url.rstrip("/") + path
                try:
                    safety.assert_safe_request(project, method, url)
                except safety.SafetyError as exc:
                    res = _blocked_result(case, method, url, exc.code, exc.message)
                else:
                    res = await _run_one(client, project, project.base_url, case,
                                         default_token, extra_headers, resolved)

            results_by_case[case.id] = res
            all_results.append(res)
            item = _persist(db, run, res)
            run_item_by_case[case.id] = item
            if res["status"] == "passed":
                note_variables(res, item, case)

        for level in levels:
            await asyncio.gather(*(run_case(case_by_id[cid]) for cid in level))

        # 环依赖：无法确定执行顺序 → 全部阻断
        for cid in sorted(cycle_ids):
            case = case_by_id[cid]
            req = case.request or {}
            method = (req.get("method") or "GET").upper()
            url = project.base_url.rstrip("/") + (req.get("path") or "/")
            res = _blocked_result(case, method, url, "dependency_cycle",
                                  "用例依赖存在环，无法确定执行顺序")
            results_by_case[cid] = res
            all_results.append(res)
            _persist(db, run, res)

    run.total = len(all_results)
    run.passed = sum(1 for r in all_results if r["status"] == "passed")
    run.failed = sum(1 for r in all_results if r["status"] != "passed")
    db.commit()
    return all_results
