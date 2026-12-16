"""分层证据归因。"""
from app.services.triage_layers import classify, TRIAGE_VERSION


def _c(**kw):
    base = dict(method="GET", path="/orders/{id}", expected={"status": 200},
                resp_status=200, item_status="failed", assert_detail={"checks": []},
                baseline=None)
    base.update(kw)
    return classify(**base)


def test_blocked_is_precondition_failed():
    v = _c(item_status="blocked", resp_status=0,
           assert_detail={"blocked": True, "code": "missing_path_params",
                          "checks": [{"name": "precondition", "ok": False}]})
    assert v["verdict"] == "precondition_failed"
    assert v["rule_hits"][0]["rule"] == "R0_PRECONDITION"


def test_transport_error_is_env():
    v = _c(item_status="error", resp_status=0)
    assert v["verdict"] == "env"
    assert v["rule_hits"][0]["rule"] == "R1_TRANSPORT"


def test_5xx_is_bug():
    v = _c(resp_status=500)
    assert v["verdict"] == "bug"
    assert v["rule_hits"][0]["rule"] == "R2_5XX"


def test_auth_bypass_is_bug():
    v = _c(expected={"status": 401}, resp_status=200)
    assert v["verdict"] == "bug"
    assert v["rule_hits"][0]["rule"] == "R3_AUTH_BYPASS"


def test_401_mismatch_is_env_but_needs_review():
    v = _c(expected={"status": 200}, resp_status=401)
    assert v["verdict"] == "env"
    assert v["needs_review"] is True


def test_field_contract_failure_is_bug():
    v = _c(item_status="failed", resp_status=200,
           assert_detail={"ok": False, "checks": [
               {"name": "status", "expected": 200, "actual": 200, "ok": True},
               {"name": "field:total", "ok": False}]})
    assert v["verdict"] == "bug"
    assert v["rule_hits"][0]["rule"] == "R5_FIELD_CONTRACT"


def test_latency_only_is_uncertain():
    v = _c(item_status="failed", resp_status=200,
           assert_detail={"ok": False, "checks": [
               {"name": "status", "expected": 200, "actual": 200, "ok": True},
               {"name": "elapsed_ms", "ok": False}]})
    assert v["verdict"] == "uncertain"
    assert v["needs_review"] is True


def test_429_is_env_rate_limit():
    v = _c(expected={"status": 200}, resp_status=429)
    assert v["verdict"] == "env"
    assert v["rule_hits"][0]["rule"] == "R9_RATE_LIMIT"
    assert v["needs_review"] is True


def test_4xx_mismatch_is_case_error():
    v = _c(expected={"status": 200}, resp_status=404)
    assert v["verdict"] == "case_error"
    assert v["rule_hits"][0]["rule"] == "R7_4XX_MISMATCH"


def test_baseline_regression_adds_evidence():
    v = _c(resp_status=500, baseline={"run_id": 3, "status": "passed"})
    assert v["verdict"] == "bug"
    assert any(r["rule"] == "B1_REGRESSION" for r in v["rule_hits"])
    assert any(e["layer"] == "baseline" for e in v["evidence"])


def test_baseline_preexisting_failure_needs_review():
    v = _c(resp_status=500, baseline={"run_id": 3, "status": "failed"})
    assert v["verdict"] == "bug"
    assert v["needs_review"] is True
    assert any(r["rule"] == "B2_PREEXISTING" for r in v["rule_hits"])


def test_version_is_stable():
    assert TRIAGE_VERSION == "v2-layered"
    assert _c(resp_status=500)["rule_hits"][0]["rule"] == _c(resp_status=500)["rule_hits"][0]["rule"]
