"""阶段 C 单元测试：预算、审批、幂等、工具参数校验（SQLite 内存库）。"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Approval, Run, ToolCall, User
from app.services import harness
from app.tools import TOOLS, execute_tool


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


def _run(db, **kw):
    u = User(email="t@x.com", name="t", password_hash="x")
    db.add(u)
    db.flush()
    r = Run(project_id=1, created_by=u.id, **kw)
    db.add(r)
    db.commit()
    return r, u


def test_approval_requires_content_match_and_is_single_use(db):
    run, user = _run(db)
    payload = {"title": "issue", "body": "x"}
    appr = harness.request_approval(db, run.id, "create_issue", "repo#1", payload)
    db.commit()

    with pytest.raises(harness.HarnessError) as e:
        harness.consume_approval(db, appr.id, "create_issue", "repo#1", payload)
    assert e.value.code == "approval_required"

    harness.approve(db, appr.id, user.id)
    db.commit()
    # 内容变了，旧批准失效
    with pytest.raises(harness.HarnessError) as e2:
        harness.consume_approval(db, appr.id, "create_issue", "repo#1",
                                 {"title": "issue", "body": "changed"})
    assert e2.value.code == "approval_content_changed"

    harness.consume_approval(db, appr.id, "create_issue", "repo#1", payload)
    db.commit()
    # 同一批准不能二次消费
    with pytest.raises(harness.HarnessError):
        harness.consume_approval(db, appr.id, "create_issue", "repo#1", payload)


def test_external_write_is_idempotent(db):
    run, _ = _run(db)
    payload = {"title": "x", "body": "y"}
    row1, created1 = harness.claim_external_write(db, run.id, "github", "issue", "repo#1", payload)
    db.commit()
    row2, created2 = harness.claim_external_write(db, run.id, "github", "issue", "repo#1", payload)
    db.commit()
    assert created1 is True and created2 is False
    assert row1.id == row2.id


def test_budget_tool_calls_blocks(db):
    run, user = _run(db, budget={"max_tool_calls": 1, "max_seconds": 100})
    harness.log_tool_call(db, run.id, "get_run_status", "read", {})
    db.commit()
    with pytest.raises(harness.BudgetExceeded):
        harness.check_budget(db, run)


def test_tool_invalid_args_is_rejected_and_logged(db):
    run, user = _run(db)
    import asyncio

    with pytest.raises(harness.HarnessError) as e:
        asyncio.run(execute_tool(db, run, user, "get_run_status", {"run_id": "not-an-int"}))
    assert e.value.code == "invalid_args"
    rows = db.query(ToolCall).filter(ToolCall.run_id == run.id).all()
    assert rows and rows[0].ok is False and rows[0].error_type == "invalid_args"


def test_unknown_tool_rejected(db):
    run, user = _run(db)
    import asyncio

    with pytest.raises(harness.HarnessError) as e:
        asyncio.run(execute_tool(db, run, user, "delete_everything", {}))
    assert e.value.code == "unknown_tool"


def test_all_tools_have_schemas():
    schemas = __import__("app.tools", fromlist=["openai_schemas"]).openai_schemas()
    names = {s["function"]["name"] for s in schemas}
    assert {"load_openapi_spec", "select_regression_cases", "run_regression",
            "get_run_status", "get_failure_evidence", "draft_issue"} <= names
    for s in schemas:
        assert s["function"]["parameters"]["type"] == "object"
