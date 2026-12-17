"""Run with python -m eval.reliability. No HTTP requests or model calls."""
import difflib
import json
from copy import deepcopy

from app.agent.context import has_bug, tool_message
from app.services.github import parse_changed_endpoints
from app.services.impact import compare_specs


def pairs():
    schema = {"type": "object", "properties": {"id": {"type": "integer"}}}
    ref = {"$ref": "#/components/schemas/Order"}
    body = {"content": {"application/json": {"schema": ref}}, "description": "ok"}
    op = {"responses": {"200": body}}
    base = {"openapi": "3.0.3", "info": {"title": "Store", "version": "1"},
            "paths": {"/orders": {"post": deepcopy(op)}, "/orders/{id}": {"get": deepcopy(op)},
                      "/status": {"get": {"responses": {"200": {"description": "ok"}}}}},
            "components": {"schemas": {"Order": schema}}}
    users = {("POST", "/orders"), ("GET", "/orders/{id}")}
    for kind in ("add", "delete", "required", "field", "response", "path_param",
                 "unused", "format", "missing_patch"):
        new = deepcopy(base)
        paths, defs = new["paths"], new["components"]["schemas"]
        expected = set()
        if kind == "add":
            paths["/health"] = paths["/status"]
            expected = {("GET", "/health")}
        elif kind == "delete":
            del paths["/orders"]
            expected = {("POST", "/orders")}
        elif kind == "required":
            defs["Order"]["required"] = ["id"]
            expected = users
        elif kind == "field":
            defs["Order"]["properties"]["id"]["type"] = "string"
            expected = users
        elif kind in ("response", "missing_patch"):
            paths["/orders"]["post"]["responses"]["400"] = {"description": "invalid"}
            expected = {("POST", "/orders")}
        elif kind == "path_param":
            paths["/orders/{id}"]["parameters"] = [
                {"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}]
            expected = {("GET", "/orders/{id}")}
        elif kind == "unused":
            defs["Unused"] = {"type": "number"}
        before = json.dumps(base, indent=2).splitlines(True)
        after = json.dumps(new, indent=4 if kind == "format" else 2).splitlines(True)
        patch = "" if kind == "missing_patch" else "".join(difflib.unified_diff(before, after))
        yield kind, base, new, patch, expected


def evaluate():
    scores = {k: {"missed": 0, "extra": 0} for k in ("patch", "snapshot")}
    scenarios = 0
    positives = 0
    for name, old, new, patch, expected in pairs():
        scenarios += 1
        positives += len(expected)
        for key, items in [("patch", parse_changed_endpoints([{"filename": "openapi.json", "patch": patch}])),
                           ("snapshot", compare_specs(old, new))]:
            actual = {(r["method"], r["path"]) for r in items}
            scores[key]["missed"] += len(expected - actual)
            scores[key]["extra"] += len(actual - expected)
    failures = {"sliced": 0, "bounded": 0}
    wrong = dict.fromkeys(failures, 0)
    for size in (100, 500, 800, 2000):
        for count in (1, 5, 10):
            for bug in (True, False):
                obj = {"run_id": 7, "count": count, "items": [
                    {"run_item_id": i, "assert_detail": {"body": "x" * size},
                     "verdict": "bug" if bug and i == count else "env"} for i in range(1, count + 1)]}
                for key, text in [("sliced", json.dumps(obj, ensure_ascii=False)[:4000]),
                                  ("bounded", tool_message(obj))]:
                    try:
                        decoded = json.loads(text)
                    except json.JSONDecodeError:
                        failures[key] += 1
                        decoded = {}
                    decision = has_bug("get_failure_evidence", decoded if key == "sliced" else obj)
                    wrong[key] += int(decision != bug)
    return {"pairs": scenarios, "expected_impacts": positives, **scores,
            "messages": 24, "parse_errors": failures, "wrong_gate": wrong}


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
