"""阶段 A/B 单元测试：安全边界、凭证隔离、脱敏、路径参数阻断。"""
from types import SimpleNamespace

import pytest

from app.services import safety
from app.services.executor import _blocked_result, _fill_path, _run_one


def _project(**kw):
    base = dict(
        base_url="http://127.0.0.1:9000",
        allowed_hosts=["127.0.0.1"],
        allowed_methods=["GET", "POST", "PUT", "PATCH"],
        dangerous_paths=[],
        allow_dangerous=False,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _case(**kw):
    req = kw.pop("request", {"method": "GET", "path": "/users", "params": {}, "json": {}})
    exp = kw.pop("expect", {"status": 200})
    return SimpleNamespace(id=1, request=req, expect=exp, **kw)


# ---------------- 目标主机 allowlist ----------------

def test_host_allowlist_blocks_unknown_host():
    with pytest.raises(safety.SafetyError) as e:
        safety.assert_safe_request(_project(), "GET", "http://evil.example.com/users")
    assert e.value.code == "host_not_allowed"


def test_host_allowlist_allows_registered_host():
    safety.assert_safe_request(_project(), "GET", "http://127.0.0.1:9000/users")


def test_empty_allowlist_falls_back_to_base_url_host():
    p = _project(allowed_hosts=[])
    safety.assert_safe_request(p, "GET", "http://127.0.0.1:9000/users")
    with pytest.raises(safety.SafetyError):
        safety.assert_safe_request(p, "GET", "http://10.0.0.1/users")


# ---------------- 方法 / 危险动作 ----------------

def test_delete_method_blocked_by_default():
    with pytest.raises(safety.SafetyError) as e:
        safety.assert_safe_request(_project(), "DELETE", "http://127.0.0.1:9000/users/1")
    assert e.value.code == "method_not_allowed"


def test_dangerous_path_blocked_even_if_method_allowed():
    with pytest.raises(safety.SafetyError) as e:
        safety.assert_safe_request(_project(), "POST", "http://127.0.0.1:9000/refund")
    assert e.value.code == "dangerous_action"


def test_dangerous_allowed_when_explicitly_enabled():
    p = _project(allow_dangerous=True)
    safety.assert_safe_request(p, "POST", "http://127.0.0.1:9000/refund")


# ---------------- 凭证隔离 ----------------

def test_case_headers_cannot_override_credentials():
    kept, dropped = safety.filter_override_headers(
        {"Authorization": "Bearer leak", "Cookie": "a=b", "X-Trace": "1"}
    )
    assert "X-Trace" in kept
    assert sorted(dropped) == ["Authorization", "Cookie"]


def test_project_credentials_used_when_case_has_none():
    # 这条语义由 executor 保证；这里验证过滤后默认凭证仍可注入的判断依据
    kept, _ = safety.filter_override_headers({"X-Trace": "1"})
    assert "authorization" not in {k.lower() for k in kept}


# ---------------- 脱敏 ----------------

def test_sanitize_text_masks_credentials_and_pii():
    raw = (
        "Authorization: Bearer abc.def.ghi\n"
        "Cookie: sessionid=SECRET123; other=1\n"
        '{"password": "p@ssw0rd", "phone": "13800138000", "email": "a@b.com"}'
    )
    out = safety.sanitize_text(raw)
    assert "abc.def.ghi" not in out
    assert "SECRET123" not in out
    assert "p@ssw0rd" not in out
    assert "13800138000" not in out
    assert "a@b.com" not in out
    assert "***" in out


def test_sanitize_headers_masks_auth():
    out = safety.sanitize_headers({"Authorization": "Bearer x", "X-Api-Key": "k", "X-Trace": "1"})
    assert out["Authorization"] == "***"
    assert out["X-Api-Key"] == "***"
    assert out["X-Trace"] == "1"


def test_sanitize_obj_recurses():
    out = safety.sanitize_obj({"token": "t", "nested": {"password": "p", "x": 1}})
    assert out["token"] == "***"
    assert out["nested"]["password"] == "***"
    assert out["nested"]["x"] == 1


# ---------------- 路径参数：不再静默填 1 ----------------

def test_fill_path_reports_missing_instead_of_filling_one():
    path, missing = _fill_path("/orders/{order_id}", {})
    assert missing == ["order_id"]
    assert "{order_id}" in path and "1" not in path.replace("{order_id}", "")


def test_fill_path_replaces_provided_values():
    path, missing = _fill_path("/orders/{order_id}", {"order_id": 42})
    assert path == "/orders/42"
    assert missing == []


def test_run_one_blocks_missing_path_param_without_request():
    import asyncio

    case = _case(request={"method": "GET", "path": "/orders/{order_id}", "params": {}, "json": {}})
    res = asyncio.run(_run_one(None, _project(), "http://127.0.0.1:9000", case, "tok"))
    assert res["status"] == "blocked"
    assert res["resp_status"] == 0
    assert res["assert_detail"]["code"] == "missing_path_params"


def test_run_one_blocks_disallowed_host_without_request():
    import asyncio

    case = _case(request={"method": "GET", "path": "/users", "params": {}, "json": {}})
    res = asyncio.run(_run_one(None, _project(allowed_hosts=["other.local"]),
                               "http://127.0.0.1:9000", case, "tok"))
    assert res["status"] == "blocked"
    assert res["assert_detail"]["code"] == "host_not_allowed"


def test_blocked_result_marks_precondition_failed():
    r = _blocked_result(_case(), "GET", "http://127.0.0.1:9000/users", "dangerous_action", "x")
    assert r["status"] == "blocked"
    assert r["assert_detail"]["blocked"] is True
