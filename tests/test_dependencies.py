"""阶段 B 单元测试：JSONPath 变量提取、依赖分层、变量注入。"""
import asyncio
from types import SimpleNamespace

from app.services.executor import (
    _dep_levels, _extract_json_path, _run_one,
)
from app.models import CaseDependency


def test_extract_json_path_variants():
    data = {"id": 7, "data": {"items": [{"order_id": 99}, {"order_id": 100}]}}
    assert _extract_json_path(data, "$.id") == (True, 7)
    assert _extract_json_path(data, "id") == (True, 7)
    assert _extract_json_path(data, "$.data.items[0].order_id") == (True, 99)
    assert _extract_json_path(data, "$.data.items[1].order_id") == (True, 100)
    assert _extract_json_path(data, "$.missing.id") == (False, None)


def test_dependency_levels_order():
    deps = [CaseDependency(id=1, case_id=2, source_case_id=1, var_name="oid", json_path="$.id"),
            CaseDependency(id=2, case_id=3, source_case_id=2, var_name="x", json_path="$.x")]
    levels, cycle = _dep_levels({1, 2, 3}, deps)
    assert levels == [[1], [2], [3]]
    assert cycle == set()


def test_dependency_cycle_detected():
    deps = [CaseDependency(id=1, case_id=1, source_case_id=2, var_name="a", json_path="$.a"),
            CaseDependency(id=2, case_id=2, source_case_id=1, var_name="b", json_path="$.b")]
    levels, cycle = _dep_levels({1, 2}, deps)
    assert levels == []
    assert cycle == {1, 2}


class _FakeResponse:
    status_code = 200
    text = '{"id": 8, "status": "created"}'

    def json(self):
        return {"id": 8, "status": "created"}


class _FakeClient:
    def __init__(self):
        self.calls = []

    async def request(self, method, url, params=None, json=None, headers=None):
        self.calls.append({"method": method, "url": url, "params": params, "headers": headers})
        return _FakeResponse()


def test_run_one_injects_bound_variable_into_path():
    project = SimpleNamespace(base_url="http://127.0.0.1:9000", allowed_hosts=["127.0.0.1"],
                              allowed_methods=["GET", "POST"], dangerous_paths=[],
                              allow_dangerous=False)
    case = SimpleNamespace(id=5, expect={"status": 200},
                           request={"method": "GET", "path": "/orders/{order_id}",
                                    "params": {}, "json": {}})
    client = _FakeClient()
    res = asyncio.run(_run_one(client, project, project.base_url, case, "tok",
                               run_vars={"order_id": 7}))
    assert res["status"] == "passed"
    assert client.calls and client.calls[0]["url"] == "http://127.0.0.1:9000/orders/7"
    assert client.calls[0]["headers"].get("Authorization") == "Bearer tok"
