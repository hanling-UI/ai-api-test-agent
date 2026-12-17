"""Compare pinned OpenAPI snapshots. Only follow references inside the same file."""
import asyncio
import base64
import binascii
import json
import re
from urllib.parse import quote, unquote

import yaml

from . import github

METHODS = set("get put post delete options head patch trace".split())
MAX_BYTES = 1_000_000


def _resolve(doc, ref):
    if not isinstance(ref, str) or not ref.startswith("#/"):
        raise ValueError("external reference")
    obj = doc
    for part in unquote(ref[2:]).split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        obj = obj[int(key)] if isinstance(obj, list) else obj[key]
    return obj


def _dependencies(doc, root):
    seen, refs, pending = set(), {}, [root]
    while pending:
        obj = pending.pop()
        if not isinstance(obj, (dict, list)) or id(obj) in seen:
            continue
        seen.add(id(obj))
        if isinstance(obj, list):
            pending.extend(obj)
            continue
        if "$ref" in obj:
            ref = obj["$ref"]
            refs[ref] = _resolve(doc, ref)
            pending.append(refs[ref])
        pending.extend(obj.values())
    return refs


def _index(doc):
    result = {}
    if doc is None:
        return result
    if not isinstance(doc, dict) or not isinstance(doc.get("paths"), dict):
        raise ValueError("missing paths")
    for path, item in doc["paths"].items():
        if path.startswith("x-"):
            continue
        if not path.startswith("/") or not isinstance(item, dict) or "$ref" in item:
            raise ValueError("unsupported path")
        for method in METHODS.intersection(item):
            op = item[method]
            if not isinstance(op, dict):
                raise ValueError("invalid operation")
            root = [op, item.get("parameters"), item.get("servers"),
                    op.get("security", doc.get("security")), doc.get("servers")]
            result[(method.upper(), path)] = root, _dependencies(doc, root)
    return result


def compare_specs(before, after):
    old, new = _index(before), _index(after)
    changes = []
    for key in sorted(old.keys() | new.keys()):
        if key not in old:
            kind, reason = "added", "新增接口"
        elif key not in new:
            kind, reason = "removed", "接口已删除，需核对旧用例"
        elif old[key][0] != new[key][0]:
            kind, reason = "modified", "操作定义、路径参数或公共配置变化"
        else:
            a, b = old[key][1], new[key][1]
            refs = sorted(k for k in a.keys() | b.keys() if k not in a or k not in b or a[k] != b[k])
            if not refs:
                continue
            kind, reason = "modified", "引用变化 " + ", ".join(refs[:3])[:220]
        changes.append(dict(method=key[0], path=key[1], change_type=kind, diff_summary=reason))
    return changes


async def _snapshot(repo, name, sha):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or not re.fullmatch(r"[0-9a-fA-F]{40,64}", sha or ""):
        raise ValueError("unpinned revision")
    if any(p in {"", ".", ".."} for p in name.split("/")):
        raise ValueError("invalid path")
    data = await github._request("GET", f"/repos/{repo}/contents/{quote(name)}?ref={sha}")
    if not isinstance(data, dict) or data.get("encoding") != "base64":
        raise ValueError("unavailable snapshot")
    raw = base64.b64decode("".join(data["content"].split()), validate=True)
    if len(raw) > MAX_BYTES:
        raise ValueError("file too large")
    text = raw.decode("utf-8-sig")
    if name.lower().endswith(".json"):
        obj = json.loads(text)
    else:
        if any(isinstance(t, yaml.tokens.AliasToken) for t in yaml.scan(text, Loader=yaml.SafeLoader)):
            raise ValueError("YAML aliases not supported")
        obj = yaml.safe_load(text)
    if obj is None:
        raise ValueError("empty document")
    return obj


async def analyze_pr(repo, pr, files):
    base = (pr.get("base") or {}).get("sha", "")
    head = (pr.get("head") or {}).get("sha", "")
    impacts, warnings = {}, []
    if (pr.get("changed_files") or 0) > len(files):
        warnings.append("PR 文件列表不完整")
    specs = [f for f in files if any(
        token in str(f.get(field, "")).lower()
        for field in ("filename", "previous_filename")
        for token in ("openapi", "swagger", "api-doc", "apispec"))]
    if len(specs) > 8:
        warnings.append("规范文件超过分析上限")
    for f in specs[:8]:
        name, state = f["filename"], f.get("status")
        try:
            before = None if state == "added" else await _snapshot(repo, f.get("previous_filename", name), base)
            after = None if state == "removed" else await _snapshot(repo, name, head)
            rows = await asyncio.to_thread(compare_specs, before, after)
        except (github.GitHubError, ValueError, KeyError, IndexError, TypeError,
                AttributeError, RecursionError, binascii.Error, yaml.YAMLError):
            warnings.append(f"{name} 无完整规范，仅按补丁估计")
            rows = [dict(row, change_type="modified", diff_summary="补丁推断，需复核")
                    for row in github.parse_changed_endpoints([f])]
        for row in rows:
            key = row["method"], row["path"]
            if key in impacts and impacts[key]["change_type"] != row["change_type"]:
                warnings.append(f"{key[0]} {key[1]} 多文件定义冲突")
                row["change_type"] = "ambiguous"
            impacts[key] = row
    if not impacts:
        warnings.append("未识别到受影响接口")
    return list(impacts.values()), warnings
