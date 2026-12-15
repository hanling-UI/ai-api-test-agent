"""轻量幂等迁移：仓库没有 Alembic，改造期间用可重复执行的 DDL 补列。

只在列不存在时执行 ALTER TABLE；不修改/删除已有数据。启动时自动跑一次。
旧数据兼容：projects.allowed_hosts 为空时回填 base_url 的主机，
这样旧项目在新增 allowlist 后仍能跑（限制为原地址），不会突然全部被拒。
"""
from __future__ import annotations

import logging

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

# (表, 列, DDL 类型)
NEW_COLUMNS: list[tuple[str, str, str]] = [
    ("projects", "allowed_hosts", "JSON"),
    ("projects", "allowed_methods", "JSON"),
    ("projects", "dangerous_paths", "JSON"),
    ("projects", "allow_dangerous", "BOOLEAN DEFAULT FALSE"),
    ("runs", "change_id", "INTEGER"),
    ("runs", "commit_sha", "VARCHAR(80) DEFAULT ''"),
    ("runs", "agent_mode", "VARCHAR(20) DEFAULT 'pipeline'"),
    ("runs", "budget", "JSON"),
    ("runs", "degraded", "BOOLEAN DEFAULT FALSE"),
    ("runs", "summary", "TEXT DEFAULT ''"),
    ("runs", "llm_calls", "INTEGER DEFAULT 0"),
    ("run_items", "verdict_evidence", "JSON"),
    ("run_items", "rule_hits", "JSON"),
    ("run_items", "triage_version", "VARCHAR(20) DEFAULT 'v1'"),
    ("run_items", "needs_review", "BOOLEAN DEFAULT FALSE"),
    ("run_items", "manual_verdict", "VARCHAR(20) DEFAULT ''"),
    ("run_items", "manual_by", "INTEGER"),
    ("run_items", "manual_note", "TEXT DEFAULT ''"),
]


def _existing_columns(insp, table: str) -> set[str]:
    try:
        return {c["name"] for c in insp.get_columns(table)}
    except Exception:  # noqa: BLE001  表不存在
        return set()


def _host_of(url: str) -> str:
    from urllib.parse import urlparse

    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:  # noqa: BLE001
        return ""


def run_migrations(engine: Engine) -> list[str]:
    """返回本次新增的列名列表（供日志/测试断言）。"""
    applied: list[str] = []
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    if "projects" not in tables:
        return applied

    stmts = []
    for table, col, ddl in NEW_COLUMNS:
        if table not in tables:
            continue
        if col not in _existing_columns(insp, table):
            stmts.append(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")

    if stmts:
        with engine.begin() as conn:
            for stmt in stmts:
                conn.execute(text(stmt))
                applied.append(stmt.split()[5] if len(stmt.split()) > 5 else stmt)
        logger.info("迁移已执行：%s", applied)

    # 回填旧项目的 allowed_hosts（为空时用 base_url 主机）
    try:
        with engine.begin() as conn:
            rows = conn.execute(
                text("SELECT id, base_url, allowed_hosts FROM projects")
            ).fetchall()
            for pid, base_url, allowed in rows:
                empty = allowed is None or (isinstance(allowed, (list, tuple)) and len(allowed) == 0)
                # JSON 列在不同驱动下可能返回字符串
                if isinstance(allowed, str):
                    empty = allowed.strip() in ("", "[]", "null")
                if not empty:
                    continue
                host = _host_of(base_url or "")
                if not host:
                    continue
                import json as _json

                conn.execute(
                    text("UPDATE projects SET allowed_hosts = :h WHERE id = :id"),
                    {"h": _json.dumps([host]), "id": pid},
                )
    except Exception as exc:  # noqa: BLE001  迁移回填失败不应阻塞启动
        logger.warning("allowed_hosts 回填失败：%s", exc)

    # 列宽扩展（Postgres）：tool_calls.level 从 VARCHAR(10) 放宽到 VARCHAR(30)
    # 这是端到端联调发现的真实问题：write_external 长度 14 会触发 StringDataRightTruncation。
    try:
        if engine.dialect.name == "postgresql" and "tool_calls" in tables:
            cols = {c["name"]: c for c in inspect(engine).get_columns("tool_calls")}
            col = cols.get("level")
            length = getattr(col["type"], "length", None) if col is not None else None
            if length is not None and length < 30:
                with engine.begin() as conn:
                    conn.execute(text("ALTER TABLE tool_calls ALTER COLUMN level TYPE VARCHAR(30)"))
                applied.append("tool_calls.level→VARCHAR(30)")
    except Exception as exc:  # noqa: BLE001
        logger.warning("tool_calls.level 扩宽失败：%s", exc)

    return applied
