import asyncio
import base64
import json
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent import loop, multi
from app.agent.context import has_bug, tool_message
from app.db import Base
from app.models import (Case, ChangeEndpoint, Endpoint, ExternalWrite, Project,
                        RegressionLink, Run, ToolCall, User)
from app.services import changes, github, harness, pipeline
from app.services.impact import analyze_pr, compare_specs
from app.tools import execute_tool
from eval.reliability import evaluate, pairs


@pytest.fixture()
def store(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    for module in (loop, multi, pipeline):
        monkeypatch.setattr(module, "SessionLocal", sessions)
    with sessions() as db:
        db.add(User(id=1, email="u@example.org", name="u", password_hash="unused"))
        db.add(Project(id=1, owner_id=1, name="demo", base_url="http://127.0.0.1:9000",
                       allowed_hosts=["127.0.0.1"]))
        db.add(Endpoint(id=1, project_id=1, method="POST", path="/orders"))
        db.add(Case(id=1, endpoint_id=1, name="status", dimension="normal",
                    request={"method": "GET", "path": "/status"}, expect={"status": 200}))
        db.add(Run(id=1, project_id=1, created_by=1))
        db.commit()
        yield db
    engine.dispose()


def test_comparison():
    scores = evaluate()
    assert scores["snapshot"] == {"missed": 0, "extra": 0}
    assert scores["parse_errors"]["bounded"] == scores["wrong_gate"]["bounded"] == 0
    assert scores["wrong_gate"]["sliced"] > 0


def test_nested_cycle():
    _, base, _, _, _ = next(pairs())
    import copy
    defs = base["components"]["schemas"]
    defs["Order"] = {"$ref": "#/components/schemas/Node"}
    defs["Node"] = {"properties": {"parent": {"$ref": "#/components/schemas/Node"}}}
    updated = copy.deepcopy(base)
    updated["components"]["schemas"]["Node"]["required"] = ["parent"]
    assert len(compare_specs(base, updated)) == 2


def test_real_import_path_with_mock_snapshots(store, monkeypatch):
    _, old, new, _, _ = list(pairs())[2]
    async def request(method, path):
        if path.endswith("/files"):
            return [{"filename": "specs/openapi.yaml", "status": "modified"}]
        if "/contents/" in path:
            raw = old if path.endswith("a" * 40) else new
            encoded = base64.b64encode(json.dumps(raw).encode()).decode()
            return {"encoding": "base64", "content": encoded}
        return {"base": {"sha": "a"*40}, "head": {"sha": "b"*40}}
    monkeypatch.setattr(github, "_request", request)
    change = asyncio.run(changes.create_change_from_pr(store, store.get(Project, 1), "demo/store", 5, 1))
    assert change.status == "needs_review"  # second consumer not imported
    rows = store.query(ChangeEndpoint).all()
    assert len(rows) == 2 and all("Order" in r.diff_summary for r in rows)
    assert {r.endpoint_id for r in rows} == {None, 1}


def test_no_snapshot_or_patch():
    assert asyncio.run(analyze_pr("demo/store", {}, [{"filename": "openapi.json"}]))[1]


def test_long_payload_masking_and_last_bug():
    result = {"run_id": 2, "items": [{"run_item_id": i, "verdict": "bug" if i == 49 else "env",
                                     "request": {"token": "secret123"}, "reason": "长" * 600}
                                    for i in range(50)]}
    text = tool_message(result)
    assert len(text) <= 4000 and json.loads(text)["omitted"] > 0
    assert has_bug("get_failure_evidence", result)
    assert "secret123" not in tool_message(result["items"][0])


class Call:
    id = "step"
    function = SimpleNamespace(name="run_regression", arguments="{}")

    def model_dump(self):
        return {"id": self.id, "function": vars(self.function)}


@pytest.mark.parametrize("mode", ["before", "after", "multi", "unknown", "denied"])
def test_timeout_dispatch_count(store, monkeypatch, mode):
    sent = []
    async def request(client, method, url, **kwargs):
        sent.append(url)
        if mode == "unknown":
            raise RuntimeError("lost execution state")
        return httpx.Response(200, json={}, request=httpx.Request(method, url))
    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    async def chat(messages, tools):
        if mode == "multi" and "变更分析角色" in messages[0]["content"]:
            return SimpleNamespace(content="read")
        if mode in ("after", "unknown") and len(messages) == 2:
            return SimpleNamespace(content="", tool_calls=[Call()])
        raise TimeoutError()
    if mode == "unknown":
        async def uncertain(rid, uid):
            sent.append(rid)
            raise RuntimeError("connection lost")
        monkeypatch.setattr(pipeline, "execute_and_analyze", uncertain)
    monkeypatch.setattr(loop, "chat_with_tools", chat)
    monkeypatch.setattr(multi, "chat_with_tools", chat)
    if mode == "multi":
        asyncio.run(multi.run_multi_agent(1, 1))
    else:
        asyncio.run(loop.run_tool_agent(1, 1, allowed_tools=[] if mode == "denied" else None, max_steps=4))
    store.expire_all()
    parent = store.get(Run, 1)
    assert parent.degraded
    assert len(sent) == (0 if mode == "denied" else 1)
    assert store.query(ExternalWrite).count() == 0
    if mode in ("unknown", "denied"):
        assert parent.status == "interrupted"
    else:
        assert parent.total == parent.passed == 1
        child = store.get(RegressionLink, 1).child_id
        out = asyncio.run(execute_tool(store, parent, store.get(User, 1), "run_regression", {}))
        assert out["run_id"] == child and out["reused"] and len(sent) == 1


def test_outside_task(store):
    store.add(Run(id=2, project_id=1, created_by=1))
    store.commit()
    with pytest.raises(harness.HarnessError, match="本次任务"):
        asyncio.run(execute_tool(store, store.get(Run, 1), store.get(User, 1),
                                 "get_failure_evidence", {"run_id": 2}))
    assert store.query(ToolCall).one().error_type == "out_of_scope"


def test_paginated_evidence_and_budget(store):
    from app.models import RunItem
    parent, user = store.get(Run, 1), store.get(User, 1)
    parent.budget = {"max_tool_calls": 2}
    for i in range(1, 4):
        store.add(RunItem(id=i, run_id=1, case_id=1, status="failed", verdict="env"))
    store.commit()

    def read(after):
        return asyncio.run(execute_tool(store, parent, user, "get_failure_evidence",
                                       {"run_id": 1, "limit": 2, "after_item_id": after}))

    first = read(0)
    assert first["has_more"] and [i["run_item_id"] for i in first["items"]] == [1, 2]
    second = read(2)
    assert not second["has_more"] and second["items"][0]["run_item_id"] == 3
    with pytest.raises(harness.BudgetExceeded):
        read(3)


def test_forged_tool_is_never_dispatched(store, monkeypatch):
    class FakeCall(Call):
        function = SimpleNamespace(name="create_issue", arguments="{}")

    async def fake(messages, tools):
        return SimpleNamespace(content="", tool_calls=[FakeCall()])

    async def summary(messages):
        assert json.loads(messages[-1]["content"])["error"] == "out_of_scope"
        return "已通过"

    monkeypatch.setattr(loop, "chat_with_tools", fake)
    monkeypatch.setattr(loop, "chat_completion", summary)
    asyncio.run(loop.run_tool_agent(1, 1, max_steps=2))
    store.expire_all()
    assert store.query(ToolCall).count() == 0
    assert store.get(Run, 1).status == "interrupted"
    assert "已通过" not in store.get(Run, 1).summary
