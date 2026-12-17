"""数据模型。"""
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(200))
    is_system_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    avatar: Mapped[str] = mapped_column(Text, default="")        # 图片 data URL 或 URL
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    base_url: Mapped[str] = mapped_column(String(300), default="http://127.0.0.1:9000")
    env: Mapped[str] = mapped_column(String(20), default="test")  # test / prod
    auth_token: Mapped[str] = mapped_column(String(200), default="")
    custom_headers: Mapped[dict] = mapped_column(JSON, default=dict)
    # 安全边界：目标主机 allowlist / 允许的方法 / 危险路径规则 / 是否允许危险动作
    allowed_hosts: Mapped[list] = mapped_column(JSON, default=list)
    allowed_methods: Mapped[list] = mapped_column(JSON, default=list)
    dangerous_paths: Mapped[list] = mapped_column(JSON, default=list)
    allow_dangerous: Mapped[bool] = mapped_column(Boolean, default=False)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ProjectMember(Base):
    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id", name="uq_member"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(String(20), default="viewer")  # admin/tester/viewer


class Endpoint(Base):
    __tablename__ = "endpoints"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    method: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str] = mapped_column(String(300), default="")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    body_schema: Mapped[dict] = mapped_column(JSON, default=dict)
    response_schema: Mapped[dict] = mapped_column(JSON, default=dict)
    auth_type: Mapped[str] = mapped_column(String(30), default="none")


class Case(Base):
    __tablename__ = "cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    endpoint_id: Mapped[int] = mapped_column(ForeignKey("endpoints.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    dimension: Mapped[str] = mapped_column(String(20), default="normal")
    request: Mapped[dict] = mapped_column(JSON, default=dict)
    expect: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(20), default="llm")
    fingerprint: Mapped[str] = mapped_column(String(80), index=True, default="")


class CaseDependency(Base):
    """用例之间的显式依赖：case_id 依赖 source_case_id 的响应里某个 JSONPath 的值。"""
    __tablename__ = "case_dependencies"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"), index=True)
    source_case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"))
    var_name: Mapped[str] = mapped_column(String(80))
    json_path: Mapped[str] = mapped_column(String(200), default="$.id")


class RunVariable(Base):
    """跨步骤变量及其来源（可追溯：哪个前置响应、哪个 JSONPath、哪个运行）。"""
    __tablename__ = "run_variables"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    value_masked: Mapped[str] = mapped_column(String(400), default="")
    value_type: Mapped[str] = mapped_column(String(20), default="")
    source_run_item_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_case_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    json_path: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(20), default="resolved")  # resolved/missing/blocked


class Change(Base):
    """一次接口变更（PR 或上传的 OpenAPI diff）。"""
    __tablename__ = "changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    source: Mapped[str] = mapped_column(String(20), default="github")  # github/upload
    repo: Mapped[str] = mapped_column(String(160), default="")
    pr_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    commit_sha: Mapped[str] = mapped_column(String(80), default="")
    base_sha: Mapped[str] = mapped_column(String(80), default="")
    title: Mapped[str] = mapped_column(String(300), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    risk_level: Mapped[str] = mapped_column(String(20), default="low")
    status: Mapped[str] = mapped_column(String(20), default="open")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ChangeEndpoint(Base):
    __tablename__ = "change_endpoints"

    id: Mapped[int] = mapped_column(primary_key=True)
    change_id: Mapped[int] = mapped_column(ForeignKey("changes.id"), index=True)
    endpoint_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    method: Mapped[str] = mapped_column(String(10), default="GET")
    path: Mapped[str] = mapped_column(String(300), default="")
    change_type: Mapped[str] = mapped_column(String(20), default="modified")  # added/modified/removed
    diff_summary: Mapped[str] = mapped_column(Text, default="")


class RegressionLink(Base):
    """Reserve a single execution per Agent task before sending requests."""
    __tablename__ = "regression_links"
    parent_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    child_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), unique=True)


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending")
    total: Mapped[int] = mapped_column(Integer, default=0)
    passed: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # 变更来源、commit 绑定、Agent 模式与预算快照
    change_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    commit_sha: Mapped[str] = mapped_column(String(80), default="")
    agent_mode: Mapped[str] = mapped_column(String(20), default="pipeline")  # pipeline/agent
    budget: Mapped[dict] = mapped_column(JSON, default=dict)
    degraded: Mapped[bool] = mapped_column(Boolean, default=False)
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ToolCall(Base):
    """一次工具调用的脱敏 trace（Agent 与确定性流水线都记）。"""
    __tablename__ = "tool_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    tool_name: Mapped[str] = mapped_column(String(80))
    level: Mapped[str] = mapped_column(String(30), default="read")  # read/execute/write_draft/write_external
    args_masked: Mapped[dict] = mapped_column(JSON, default=dict)
    result_summary: Mapped[str] = mapped_column(Text, default="")
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    error_type: Mapped[str] = mapped_column(String(40), default="")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    approval_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Approval(Base):
    """服务端审批记录。批准绑定目标与内容哈希；内容变化后旧批准失效。"""
    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    action: Mapped[str] = mapped_column(String(40))  # create_issue / comment / write_request
    target: Mapped[str] = mapped_column(String(300), default="")
    content_hash: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending/approved/rejected/consumed
    approved_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExternalWrite(Base):
    """外部写操作幂等表：同一个 run + 系统 + 内容指纹只允许写一次。"""
    __tablename__ = "external_writes"
    __table_args__ = (UniqueConstraint("run_id", "system", "content_hash", name="uq_external_write"),
                      UniqueConstraint("idempotency_key", name="uq_idem_key"))

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    system: Mapped[str] = mapped_column(String(30), default="github")
    kind: Mapped[str] = mapped_column(String(30), default="issue")
    target: Mapped[str] = mapped_column(String(300), default="")
    content_hash: Mapped[str] = mapped_column(String(80), default="")
    idempotency_key: Mapped[str] = mapped_column(String(120), default="")
    status: Mapped[str] = mapped_column(String(20), default="created")  # created/failed
    external_url: Mapped[str] = mapped_column(String(400), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RunItem(Base):
    __tablename__ = "run_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), index=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id"))
    status: Mapped[str] = mapped_column(String(20))  # passed / failed / error
    request: Mapped[dict] = mapped_column(JSON, default=dict)
    resp_status: Mapped[int] = mapped_column(Integer, default=0)
    resp_body: Mapped[str] = mapped_column(Text, default="")
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    assert_detail: Mapped[dict] = mapped_column(JSON, default=dict)
    verdict: Mapped[str] = mapped_column(String(20), default="")  # bug/case_error/env/precondition_failed/uncertain
    verdict_reason: Mapped[str] = mapped_column(Text, default="")
    # 证据与规则命中、版本、人工改判
    verdict_evidence: Mapped[list] = mapped_column(JSON, default=list)
    rule_hits: Mapped[list] = mapped_column(JSON, default=list)
    triage_version: Mapped[str] = mapped_column(String(20), default="v1")
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    manual_verdict: Mapped[str] = mapped_column(String(20), default="")
    manual_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    manual_note: Mapped[str] = mapped_column(Text, default="")


class Issue(Base):
    __tablename__ = "issues"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    endpoint_id: Mapped[int] = mapped_column(ForeignKey("endpoints.id"))
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"))
    run_item_id: Mapped[int] = mapped_column(ForeignKey("run_items.id"))
    title: Mapped[str] = mapped_column(String(300))
    severity: Mapped[str] = mapped_column(String(20), default="medium")
    steps: Mapped[str] = mapped_column(Text, default="")
    expected: Mapped[str] = mapped_column(Text, default="")
    actual: Mapped[str] = mapped_column(Text, default="")
    curl: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft/submitted
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(50))
    target: Mapped[str] = mapped_column(String(200), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
