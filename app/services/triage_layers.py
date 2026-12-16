"""分层证据归因。

不再只用 HTTP 状态码一条规则判定，而是按证据层次：
  1 transport   连接失败/超时/TLS → env
  2 precondition 前置数据/路径参数失败 → precondition_failed（不发请求）
  3 http/assert 状态码、字段断言、耗时断言
  4 baseline    同一用例在之前运行中的结果（回归/既存）
  5 uncertain   证据不足或冲突 → 需人工复核，不硬判 bug

输出包含 verdict、evidence（逐层证据）、rule_hits（规则 ID+输入）、needs_review。
规则与顺序是确定的：相同输入和同一版本给出相同分类。
"""
from __future__ import annotations

TRIAGE_VERSION = "v2-layered"

SEVERITY = {
    "bug": "high",
    "case_error": "low",
    "env": "medium",
    "precondition_failed": "low",
    "uncertain": "medium",
}


def _rule(rule_id: str, inputs: dict, detail: str) -> dict:
    return {"rule": rule_id, "inputs": inputs, "detail": detail}


def classify(
    *,
    method: str,
    path: str,
    expected: dict,
    resp_status: int,
    item_status: str,
    assert_detail: dict | None,
    baseline: dict | None = None,
    case_name: str = "",
) -> dict:
    """返回 {verdict, reason, evidence, rule_hits, confidence, needs_review}。"""
    detail = assert_detail or {}
    want = int((expected or {}).get("status", 200))
    got = int(resp_status or 0)
    evidence: list[dict] = []
    rule_hits: list[dict] = []

    # 0. 阻断（安全策略/前置依赖/路径参数缺失）：已经由执行层确认，不发送请求
    if detail.get("blocked") or item_status == "blocked":
        code = detail.get("code", "blocked")
        reason = f"前置条件未满足（{code}），未发送请求，不记为服务缺陷"
        rule_hits.append(_rule("R0_PRECONDITION", {"code": code}, reason))
        evidence.append({"layer": "precondition", "code": code,
                         "detail": detail.get("checks", []), "ok": False})
        return {
            "verdict": "precondition_failed", "reason": reason,
            "evidence": evidence, "rule_hits": rule_hits,
            "confidence": 0.95, "needs_review": False,
        }

    # 1. 传输层：请求没有拿到响应
    if item_status == "error" or got == 0:
        reason = "请求未获得响应（连接失败/超时/TLS），属于环境/网络问题"
        rule_hits.append(_rule("R1_TRANSPORT", {"status": item_status, "resp": got}, reason))
        evidence.append({"layer": "transport", "detail": detail.get("checks", []), "ok": False})
        return {
            "verdict": "env", "reason": reason, "evidence": evidence,
            "rule_hits": rule_hits, "confidence": 0.9, "needs_review": False,
        }

    verdict = "uncertain"
    reason = ""
    confidence = 0.6
    needs_review = False

    # 3. HTTP / 断言层
    if got >= 500 and want < 500:
        verdict = "bug"
        reason = f"接口返回 {got}，服务端未处理该输入（期望 {want}）"
        rule_hits.append(_rule("R2_5XX", {"want": want, "got": got}, reason))
        evidence.append({"layer": "http", "want": want, "got": got, "ok": False})
        confidence = 0.95
    elif want == 401 and got == 200:
        verdict = "bug"
        reason = "未携带凭证却返回 200，鉴权可绕过"
        rule_hits.append(_rule("R3_AUTH_BYPASS", {"want": want, "got": got}, reason))
        evidence.append({"layer": "http", "want": want, "got": got, "ok": False})
        confidence = 0.95
    elif got in (401, 403) and want != got:
        verdict = "env"
        reason = f"返回 {got}：凭证缺失/过期或权限配置问题，需确认登录态后复核"
        rule_hits.append(_rule("R4_AUTH_ENV", {"want": want, "got": got}, reason))
        evidence.append({"layer": "http", "want": want, "got": got, "ok": False})
        confidence = 0.75
        needs_review = True  # 401 也可能是权限缺陷，不能直接结束
    elif got == 429:
        verdict = "env"
        reason = "返回 429：请求被限流/配额受限，不是接口缺陷，需检查调用频率或稍后重试"
        rule_hits.append(_rule("R9_RATE_LIMIT", {"want": want, "got": got}, reason))
        evidence.append({"layer": "http", "want": want, "got": got, "ok": False})
        confidence = 0.8
        needs_review = True
    else:
        failed_checks = [c for c in detail.get("checks", []) if not c.get("ok")]
        field_fail = [c for c in failed_checks if str(c.get("name", "")).startswith("field:")]
        latency_fail = [c for c in failed_checks if c.get("name") == "elapsed_ms"]
        status_fail = [c for c in failed_checks if c.get("name") == "status"]

        if field_fail and not status_fail:
            verdict = "bug"
            reason = f"状态码符合期望（{got}），但响应字段不符合断言：{[c['name'] for c in field_fail]}"
            rule_hits.append(_rule("R5_FIELD_CONTRACT", {"checks": field_fail}, reason))
            evidence.append({"layer": "assert", "failed": field_fail, "ok": False})
            confidence = 0.85
        elif latency_fail and not status_fail and not field_fail:
            verdict = "uncertain"
            reason = "仅耗时断言失败，可能是环境抖动，需要人工复核（不直接判缺陷）"
            rule_hits.append(_rule("R6_LATENCY_ONLY", {"checks": latency_fail}, reason))
            evidence.append({"layer": "assert", "failed": latency_fail, "ok": False})
            confidence = 0.5
            needs_review = True
        elif want < 500 and 400 <= got < 500 and got != want:
            verdict = "case_error"
            reason = f"期望 {want}，实际 {got}，二者都是客户端错误，应检查用例断言或测试数据"
            rule_hits.append(_rule("R7_4XX_MISMATCH", {"want": want, "got": got}, reason))
            evidence.append({"layer": "http", "want": want, "got": got, "ok": False})
            confidence = 0.8
        else:
            verdict = "uncertain"
            reason = f"期望 {want}，实际 {got}，现有证据不足以判定缺陷归属，需要人工复核"
            rule_hits.append(_rule("R8_UNCERTAIN", {"want": want, "got": got}, reason))
            evidence.append({"layer": "http", "want": want, "got": got, "ok": False})
            confidence = 0.4
            needs_review = True

    # 4. 历史基线层
    if baseline:
        base_status = baseline.get("verdict") or ("passed" if baseline.get("status") == "passed" else baseline.get("status", ""))
        baseline_ok = baseline.get("status") == "passed"
        current_ok = item_status == "passed"
        evidence.append({
            "layer": "baseline",
            "baseline_run_id": baseline.get("run_id"),
            "baseline_status": baseline.get("status"),
            "current_status": item_status,
            "ok": baseline_ok == current_ok,
        })
        if baseline_ok and not current_ok:
            rule_hits.append(_rule("B1_REGRESSION",
                                   {"baseline_run": baseline.get("run_id")},
                                   "该用例在之前运行中通过，本次失败，疑似回归"))
            confidence = min(0.98, confidence + 0.03)
        elif not baseline_ok and not current_ok:
            rule_hits.append(_rule("B2_PREEXISTING",
                                   {"baseline_run": baseline.get("run_id")},
                                   "该用例在之前运行中也失败，非本次变更引入，需复核是否既存问题"))
            needs_review = True

    if not evidence:
        verdict = "uncertain"
        reason = "缺少可用证据，需要人工复核"
        confidence = 0.3
        needs_review = True

    return {
        "verdict": verdict,
        "reason": reason,
        "evidence": evidence,
        "rule_hits": rule_hits,
        "confidence": round(confidence, 2),
        "needs_review": needs_review,
    }
