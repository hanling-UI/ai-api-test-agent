"""基线用例（人工维护）。

为什么需要它们：
模型生成的用例覆盖面广，但不保证命中那几个**已知的、必须被发现的**缺陷。
基线用例是"回归底线"——每次跑批都必须过，不过就是真 bug。

面试可以讲：LLM 生成 + 人工基线，两者互补，避免"全靠模型"的不确定性。
"""

GOLDEN_CASES = [
    {
        "method": "POST",
        "path": "/users",
        "name": "[基线] 缺少 name 应返回 400",
        "dimension": "error",
        "request": {"params": {}, "json": {"email": "tester@demo.com"}, "headers": {},
                    "auth_bypass": False},
        "expect": {"status": 400, "json_has": {}, "max_ms": 3000},
    },
    {
        "method": "GET",
        "path": "/orders/{order_id}",
        "name": "[基线] 未带凭证读取订单应返回 401",
        "dimension": "auth",
        "request": {"params": {"order_id": 1}, "json": {}, "headers": {},
                    "auth_bypass": True},
        "expect": {"status": 401, "json_has": {}, "max_ms": 3000},
    },
    {
        "method": "GET",
        "path": "/users",
        "name": "[基线] page=-1 应返回 400",
        "dimension": "boundary",
        "request": {"params": {"page": -1}, "json": {}, "headers": {},
                    "auth_bypass": False},
        "expect": {"status": 400, "json_has": {}, "max_ms": 3000},
    },
    {
        "method": "GET",
        "path": "/health",
        "name": "[基线] 健康检查应返回 200",
        "dimension": "normal",
        "request": {"params": {}, "json": {}, "headers": {}, "auth_bypass": False},
        "expect": {"status": 200, "json_has": {"status": "ok"}, "max_ms": 3000},
    },
]


# 演示用的确定性用例（不依赖模型生成）。
# 说明：其中一条故意写成错误期望（用户ID为0仍期望200），用来展示“用例问题(case_error)”
# 与“接口缺陷(bug)”的区分；名字里也标明[演示]；另有一条缺路径参数的用例用来展示 blocked。
DEMO_CASES = [
    {
        "method": "POST", "path": "/orders",
        "name": "[演示] 用例问题：用户ID为0仍期望200",
        "dimension": "boundary",
        "request": {"params": {}, "json": {"user_id": 0, "amount": 99}, "headers": {},
                    "auth_bypass": False},
        "expect": {"status": 200, "json_has": {}, "max_ms": 3000},
    },
    {
        "method": "GET", "path": "/orders/{order_id}",
        "name": "[演示] 正常查询订单应返回 200",
        "dimension": "normal",
        "request": {"params": {"order_id": 1}, "json": {}, "headers": {},
                    "auth_bypass": False},
        "expect": {"status": 200, "json_has": {}, "max_ms": 3000},
    },
    {
        "method": "GET", "path": "/orders/{order_id}",
        "name": "[演示] 查询不存在的订单应返回 404",
        "dimension": "error",
        "request": {"params": {"order_id": 999999}, "json": {}, "headers": {},
                    "auth_bypass": False},
        "expect": {"status": 404, "json_has": {}, "max_ms": 3000},
    },
    {
        "method": "GET", "path": "/orders/{order_id}",
        "name": "[演示] 缺少 order_id 的查询（应被 blocked）",
        "dimension": "error",
        "request": {"params": {}, "json": {}, "headers": {}, "auth_bypass": False},
        "expect": {"status": 200, "json_has": {}, "max_ms": 3000},
    },
    {
        "method": "GET", "path": "/orders",
        "name": "[演示] 正常列出订单应返回 200",
        "dimension": "normal",
        "request": {"params": {}, "json": {}, "headers": {}, "auth_bypass": False},
        "expect": {"status": 200, "json_has": {}, "max_ms": 3000},
    },
    {
        "method": "POST", "path": "/users",
        "name": "[演示] 未带凭证创建用户应返回 401",
        "dimension": "auth",
        "request": {"params": {}, "json": {"email": "x@demo.com", "name": "x"},
                    "headers": {}, "auth_bypass": True},
        "expect": {"status": 401, "json_has": {}, "max_ms": 3000},
    },
]
