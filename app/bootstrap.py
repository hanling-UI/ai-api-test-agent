"""首次启动自动初始化：账号 + 示例项目 + 接口 + 基线用例。

不调模型（省钱、秒级完成），生成更用例留给用户在界面点。
幂等：已经有数据就跳过。
"""
import logging
import os

import httpx

from .db import SessionLocal
from .fixtures import DEMO_CASES, GOLDEN_CASES
from .models import Case, CaseDependency, Endpoint, Project, ProjectMember, User
from .security import hash_password
from .services.generator import fingerprint
from .services.parser import parse_openapi

logger = logging.getLogger(__name__)

ACCOUNTS = [
    ("admin@demo.com", "管理员", True),
    ("tester@demo.com", "测试同学", False),
    ("viewer@demo.com", "只读访客", False),
]
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "demo1234")
TARGET_BASE_URL = os.getenv("TARGET_BASE_URL", "http://127.0.0.1:9000")


def _ensure_users(db) -> dict:
    users = {}
    for email, name, is_admin in ACCOUNTS:
        user = db.query(User).filter(User.email == email).first()
        if user is None:
            user = User(email=email, name=name, password_hash=hash_password(DEMO_PASSWORD))
            db.add(user)
            db.flush()
        if is_admin:
            user.is_system_admin = True
        users[email] = user
    db.commit()
    return users


def _ensure_project(db, admin: User) -> Project:
    project = db.query(Project).filter(Project.name == "示例商城 API").first()
    if project is None:
        from .services.safety import host_of

        project = Project(name="示例商城 API", base_url=TARGET_BASE_URL,
                          env="test", auth_token="mock-token", owner_id=admin.id,
                          allowed_hosts=[host_of(TARGET_BASE_URL)],
                          allowed_methods=["GET", "POST", "PUT", "PATCH"])
        db.add(project)
        db.flush()
    elif not project.allowed_hosts:
        from .services.safety import host_of

        project.allowed_hosts = [host_of(project.base_url)]
    roles = {"admin@demo.com": "admin", "tester@demo.com": "tester", "viewer@demo.com": "viewer"}
    for email, role in roles.items():
        user = db.query(User).filter(User.email == email).first()
        if not user:
            continue
        exists = (db.query(ProjectMember)
                  .filter(ProjectMember.project_id == project.id,
                          ProjectMember.user_id == user.id).first())
        if not exists:
            db.add(ProjectMember(project_id=project.id, user_id=user.id, role=role))
    db.commit()
    return project


def _ensure_endpoints(db, project: Project) -> int:
    if db.query(Endpoint).filter(Endpoint.project_id == project.id).count() > 0:
        return 0
    try:
        with httpx.Client(timeout=6, trust_env=False) as client:
            spec = client.get(f"{TARGET_BASE_URL.rstrip('/')}/openapi.json").json()
    except Exception as exc:  # noqa: BLE001  被测服务还没起来就跳过
        logger.warning("初始化：拉取 OpenAPI 失败（%s），跳过接口导入", exc)
        return 0

    endpoints = parse_openapi(spec)
    for ep in endpoints:
        db.add(Endpoint(project_id=project.id, **ep))
    db.commit()
    return len(endpoints)


def _ensure_golden_cases(db, project: Project) -> int:
    endpoints = db.query(Endpoint).filter(Endpoint.project_id == project.id).all()
    by_key = {(e.method.upper(), e.path): e for e in endpoints}
    added = 0
    for item in GOLDEN_CASES:
        ep = by_key.get((item["method"].upper(), item["path"]))
        if ep is None:
            continue
        request = {**item["request"], "method": ep.method, "path": ep.path}
        fp = fingerprint(ep, item["dimension"], request)
        if db.query(Case).filter(Case.fingerprint == fp).first():
            continue
        db.add(Case(endpoint_id=ep.id, name=item["name"], dimension=item["dimension"],
                    request=request, expect=item["expect"], source="manual", fingerprint=fp))
        added += 1
    db.commit()
    return added


def _ensure_demo_cases(db, project: Project) -> int:
    """确定性演示用例（不依赖模型生成）；按指纹幂等。"""
    endpoints = db.query(Endpoint).filter(Endpoint.project_id == project.id).all()
    by_key = {(e.method.upper(), e.path): e for e in endpoints}
    added = 0
    for item in DEMO_CASES:
        ep = by_key.get((item["method"].upper(), item["path"]))
        if ep is None:
            continue
        request = {**item["request"], "method": ep.method, "path": ep.path}
        fp = fingerprint(ep, item["dimension"], request)
        if db.query(Case).filter(Case.fingerprint == fp).first():
            continue
        db.add(Case(endpoint_id=ep.id, name=item["name"], dimension=item["dimension"],
                    request=request, expect=item["expect"], source="manual", fingerprint=fp))
        added += 1
    db.commit()
    return added


def _ensure_dependency_demo(db, project: Project) -> int:
    """演示用的跨步骤依赖链：POST /orders 创建 → 提取 $.id → GET /orders/{order_id}。

    幂等：按用例名称判断是否已存在。
    """
    endpoints = db.query(Endpoint).filter(Endpoint.project_id == project.id).all()
    by_key = {(e.method.upper(), e.path): e for e in endpoints}
    create_ep = by_key.get(("POST", "/orders"))
    get_ep = by_key.get(("GET", "/orders/{order_id}"))
    if create_ep is None or get_ep is None:
        return 0

    created = 0
    name_create = "[依赖链] 创建订单（提取 id 供后续查询）"
    name_query = "[依赖链] 查询刚创建的订单"
    create_case = db.query(Case).filter(Case.name == name_create).first()
    if create_case is None:
        req = {"method": "POST", "path": "/orders", "params": {},
               "json": {"user_id": 1, "amount": 99.0}, "headers": {}, "auth_bypass": False}
        fp = fingerprint(create_ep, "dependency", req)
        create_case = Case(endpoint_id=create_ep.id, name=name_create, dimension="dependency",
                           request=req, expect={"status": 200, "json_has": {"id": None}},
                           source="manual", fingerprint=fp)
        db.add(create_case)
        db.flush()
        created += 1
    query_case = db.query(Case).filter(Case.name == name_query).first()
    if query_case is None:
        req = {"method": "GET", "path": "/orders/{order_id}", "params": {},
               "json": {}, "headers": {}, "auth_bypass": False}
        fp = fingerprint(get_ep, "dependency", req)
        query_case = Case(endpoint_id=get_ep.id, name=name_query, dimension="dependency",
                          request=req, expect={"status": 200}, source="manual", fingerprint=fp)
        db.add(query_case)
        db.flush()
        created += 1
    dep = db.query(CaseDependency).filter(
        CaseDependency.case_id == query_case.id,
        CaseDependency.source_case_id == create_case.id,
    ).first()
    if dep is None:
        db.add(CaseDependency(case_id=query_case.id, source_case_id=create_case.id,
                              var_name="order_id", json_path="$.id"))
        created += 1
    db.commit()
    return created


def bootstrap() -> None:
    db = SessionLocal()
    try:
        users = _ensure_users(db)
        project = _ensure_project(db, users["admin@demo.com"])
        n_ep = _ensure_endpoints(db, project)
        n_case = _ensure_golden_cases(db, project)
        n_demo = _ensure_demo_cases(db, project)
        n_dep = _ensure_dependency_demo(db, project)
        logger.info("初始化完成：项目=%s，新增接口 %s，新增基线用例 %s，演示用例 %s，依赖链 %s",
                    project.name, n_ep, n_case, n_demo, n_dep)
    except Exception as exc:  # noqa: BLE001
        logger.warning("初始化跳过（%s）", exc)
    finally:
        db.close()
