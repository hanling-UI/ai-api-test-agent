"""PR diff 解析、审批+幂等外部写入（monkeypatch GitHub）。"""
import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Case, Endpoint, Project, Run, RunItem, User
from app.services import github, harness
from app.services.github import parse_changed_endpoints
from app.tools import execute_tool

SAMPLE_FILES = [{
    "filename": "openapi.json",
    "patch": (
        "@@ -1 +1 @@\n"
        "+  \"/refunds\": {\n"
        "+    \"post\": {\"summary\": \"Create refund\"}\n"
        "+  },\n"
        "+  \"/orders/{order_id}\": {\n"
        "+    \"get\": {\"summary\": \"Get order\"}\n"
    ),
}]


def test_parse_changed_endpoints():
    eps = parse_changed_endpoints(SAMPLE_FILES)
    assert {"method": "POST", "path": "/refunds"} in eps
    assert {"method": "GET", "path": "/orders/{order_id}"} in eps
    assert len(eps) == 2


def test_non_openapi_file_ignored():
    files = [{"filename": "README.md", "patch": "+  \"/foo\": {\n+    \"get\": {}\n"}]
    assert parse_changed_endpoints(files) == []


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool, future=True)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = Session()
    try:
        yield session
    finally:
        session.close()


def _setup(db):
    user = User(email="t@x.com", name="t", password_hash="x")
    db.add(user)
    db.flush()
    project = Project(name="p", base_url="http://127.0.0.1:9000", allowed_hosts=["127.0.0.1"],
                      owner_id=user.id)
    db.add(project)
    db.flush()
    ep = Endpoint(project_id=project.id, method="GET", path="/orders/{order_id}")
    db.add(ep)
    db.flush()
    case = Case(endpoint_id=ep.id, name="c", dimension="normal",
                request={"method": "GET", "path": "/orders/{order_id}"}, expect={"status": 200})
    db.add(case)
    db.flush()
    run = Run(project_id=project.id, created_by=user.id)
    db.add(run)
    db.flush()
    item = RunItem(run_id=run.id, case_id=case.id, status="failed", resp_status=500,
                   verdict="bug", verdict_reason="500")
    db.add(item)
    db.commit()
    return user, run, item


def _approval(db, run, item):
    from app.services import github as gh
    from app.services.issues import external_issue_payload

    case = db.get(Case, item.case_id)
    ep = db.get(Endpoint, case.endpoint_id)
    payload = external_issue_payload(run, item, case, ep, run.id)
    target = f"{gh.default_repo()}#run{run.id}/item{item.id}"
    row = harness.request_approval(db, run.id, "create_issue", target, payload)
    db.commit()
    return row


def test_create_issue_requires_approval_and_is_idempotent(db, monkeypatch):
    user, run, item = _setup(db)
    calls = []

    async def fake_create(repo, title, body, labels=None):
        calls.append(repo)
        return {"number": 7, "html_url": f"https://github.com/{repo}/issues/7"}

    monkeypatch.setattr(github, "create_issue", fake_create)

    # 1) 未批准 → 拒绝，不写外部
    with pytest.raises(harness.HarnessError) as e:
        asyncio.run(execute_tool(db, run, user, "create_issue",
                                 {"run_id": run.id, "run_item_id": item.id, "approval_id": 999}))
    assert calls == []

    # 2) 批准 → 写入一次
    appr = _approval(db, run, item)
    harness.approve(db, appr.id, user.id)
    db.commit()
    res = asyncio.run(execute_tool(db, run, user, "create_issue",
                                   {"run_id": run.id, "run_item_id": item.id, "approval_id": appr.id}))
    assert res["issue_url"].endswith("/issues/7")
    assert len(calls) == 1

    # 3) 再次请求批准并调用 → 幂等，不重复创建
    appr2 = _approval(db, run, item)
    harness.approve(db, appr2.id, user.id)
    db.commit()
    res2 = asyncio.run(execute_tool(db, run, user, "create_issue",
                                    {"run_id": run.id, "run_item_id": item.id, "approval_id": appr2.id}))
    assert res2.get("idempotent") is True
    assert len(calls) == 1


def test_lost_response_never_causes_second_issue(db, monkeypatch):
    user, run, item = _setup(db)
    attempts = []

    async def timeout(*args, **kwargs):
        attempts.append(1)
        raise github.GitHubError("github_unreachable", "timeout after send")

    monkeypatch.setattr(github, "create_issue", timeout)
    for code in ("github_unreachable", "external_write_pending"):
        approval = _approval(db, run, item)
        harness.approve(db, approval.id, user.id)
        db.commit()
        with pytest.raises(harness.HarnessError) as exc:
            asyncio.run(execute_tool(db, run, user, "create_issue", {
                "run_id": run.id, "run_item_id": item.id, "approval_id": approval.id}))
        assert exc.value.code == code
    assert attempts == [1]
