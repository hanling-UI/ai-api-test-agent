"""安全边界：目标主机限制、HTTP 方法策略、危险动作策略、凭证隔离、脱敏。

原则（与改造方案一致）：
- 普通程序负责安全，模型只能请求有限工具；
- 未登记的目标主机一律拒绝（应用层校验，不依赖前端）；
- 用例/模型生成的请求头不得覆盖项目配置里的认证凭证；
- 落库、trace、日志、模型 prompt 中的凭证都必须经过同一个 sanitize 入口。
"""
from __future__ import annotations

import re
from typing import Any

from urllib.parse import urlparse

# 用例/模型不得覆盖的认证头
SENSITIVE_HEADERS = {
    "authorization",
    "cookie",
    "set-cookie",
    "x-api-key",
    "api-key",
    "apikey",
    "proxy-authorization",
    "x-auth-token",
}

# 默认允许的方法：DELETE 等破坏性方法必须由项目显式开启
DEFAULT_ALLOWED_METHODS = ("GET", "POST", "PUT", "PATCH")

# 默认危险路径（正则，命中即视为有副作用的动作）
DEFAULT_DANGEROUS_PATTERNS = (
    r"/refund",
    r"/pay",
    r"/charge",
    r"/settle",
    r"/transfer",
    r"/withdraw",
    r"/delete",
    r"/cancel",
    r"/submit",
)

MASK = "***"


class SafetyError(Exception):
    """安全策略拒绝。code 用于程序判断，message 可直接展示给用户。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def host_of(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:  # noqa: BLE001
        return ""


def allowed_hosts(project: Any) -> set[str]:
    """项目允许访问的主机集合。未配置时退回 base_url 所在主机（兼容旧数据）。"""
    raw = getattr(project, "allowed_hosts", None)
    hosts = set()
    if isinstance(raw, (list, tuple, set)):
        hosts = {str(h).strip().lower() for h in raw if str(h).strip()}
    if not hosts:
        base_host = host_of(getattr(project, "base_url", "") or "")
        if base_host:
            hosts = {base_host}
    return hosts


def assert_host_allowed(project: Any, url: str) -> None:
    host = host_of(url)
    allowed = allowed_hosts(project)
    if not host:
        raise SafetyError("invalid_url", f"无法解析目标地址：{url}")
    if host not in allowed:
        raise SafetyError(
            "host_not_allowed",
            f"目标主机 {host} 未在项目 allowlist 中（当前允许：{sorted(allowed) or '无'}）",
        )


def allowed_methods(project: Any) -> set[str]:
    raw = getattr(project, "allowed_methods", None)
    if isinstance(raw, (list, tuple, set)) and raw:
        return {str(m).upper() for m in raw}
    return {m.upper() for m in DEFAULT_ALLOWED_METHODS}


def assert_method_allowed(project: Any, method: str) -> None:
    m = (method or "GET").upper()
    allowed = allowed_methods(project)
    if m not in allowed:
        raise SafetyError(
            "method_not_allowed",
            f"方法 {m} 不在项目允许的方法列表中（当前允许：{sorted(allowed)}）",
        )


def dangerous_patterns(project: Any) -> list[str]:
    raw = getattr(project, "dangerous_paths", None)
    if isinstance(raw, (list, tuple)) and raw:
        return [str(p) for p in raw]
    return list(DEFAULT_DANGEROUS_PATTERNS)


def is_dangerous(project: Any, method: str, path: str) -> bool:
    """删除/支付/退款等有副作用的动作默认不自动执行。"""
    if (method or "").upper() == "DELETE":
        return True
    target = (path or "").lower()
    for pat in dangerous_patterns(project):
        try:
            if re.search(pat, target):
                return True
        except re.error:
            if pat.lower() in target:
                return True
    return False


def assert_safe_request(project: Any, method: str, url: str) -> None:
    """发送前的完整安全检查。"""
    assert_host_allowed(project, url)
    assert_method_allowed(project, method)
    path = urlparse(url).path or "/"
    if is_dangerous(project, method, path) and not bool(
        getattr(project, "allow_dangerous", False)
    ):
        raise SafetyError(
            "dangerous_action",
            f"{method} {path} 被识别为有副作用的动作，默认不允许自动执行"
            "（需在项目配置中显式开启 allow_dangerous 并走人工审批）",
        )


# ---------------------------------------------------------------------------
# 凭证隔离
# ---------------------------------------------------------------------------

def filter_override_headers(headers: dict | None) -> tuple[dict, list[str]]:
    """用例/模型提供的请求头里，去掉认证类头，返回 (过滤后, 被去掉的头名列表)。"""
    if not headers:
        return {}, []
    kept, dropped = {}, []
    for k, v in headers.items():
        if str(k).strip().lower() in SENSITIVE_HEADERS:
            dropped.append(str(k))
            continue
        kept[k] = v
    return kept, dropped


# ---------------------------------------------------------------------------
# 脱敏（唯一入口）
# ---------------------------------------------------------------------------

_BEARER = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.I)
_BASIC = re.compile(r"(Basic\s+)[A-Za-z0-9+/=]+", re.I)
_COOKIE_PAIR = re.compile(
    r"\b(sessionid|session|jsessionid|token|auth|gptr_access|PHPSESSID)\s*=\s*[^;\s\"']+",
    re.I,
)
_KV = re.compile(
    r"((?:password|passwd|pwd|token|secret|api[_-]?key|access[_-]?token|refresh[_-]?token)"
    r"\s*[\"']?\s*[:=]\s*[\"']?)([^\"'\s,;}]+)",
    re.I,
)
_AUTH_HEADER_LINE = re.compile(r"((?:authorization|proxy-authorization|x-api-key|api-key)\s*:\s*)([^\r\n]+)", re.I)
_COOKIE_HEADER_LINE = re.compile(r"((?:set-)?cookie\s*:\s*)([^\r\n]+)", re.I)
_PHONE = re.compile(r"\b1[3-9]\d{9}\b")
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_IDCARD = re.compile(r"\b\d{17}[\dXx]\b")


def sanitize_text(text: str | None, max_len: int | None = None) -> str:
    """把文本里的凭证/个人信息替换成 ***。所有落库与展示都走这里。"""
    if text is None:
        return ""
    s = str(text)
    s = _AUTH_HEADER_LINE.sub(lambda m: m.group(1) + MASK, s)
    s = _COOKIE_HEADER_LINE.sub(lambda m: m.group(1) + MASK, s)
    s = _BEARER.sub(lambda m: m.group(1) + MASK, s)
    s = _BASIC.sub(lambda m: m.group(1) + MASK, s)
    s = _COOKIE_PAIR.sub(lambda m: m.group(1) + "=" + MASK, s)
    s = _KV.sub(lambda m: m.group(1) + MASK, s)
    s = _PHONE.sub(MASK, s)
    s = _EMAIL.sub(MASK, s)
    s = _IDCARD.sub(MASK, s)
    if max_len is not None and len(s) > max_len:
        s = s[:max_len]
    return s


def sanitize_headers(headers: dict | None) -> dict:
    out = {}
    for k, v in (headers or {}).items():
        if str(k).strip().lower() in SENSITIVE_HEADERS:
            out[k] = MASK
        else:
            out[k] = sanitize_text(str(v))
    return out


def sanitize_obj(obj: Any) -> Any:
    """递归脱敏 dict/list/str。"""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if str(k).strip().lower() in SENSITIVE_HEADERS:
                out[k] = MASK
            elif str(k).strip().lower() in {
                "password", "passwd", "pwd", "token", "secret", "api_key", "apikey",
            }:
                out[k] = MASK
            else:
                out[k] = sanitize_obj(v)
        return out
    if isinstance(obj, (list, tuple)):
        return [sanitize_obj(v) for v in obj]
    if isinstance(obj, str):
        return sanitize_text(obj)
    return obj
