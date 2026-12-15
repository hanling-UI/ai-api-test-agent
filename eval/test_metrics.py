"""Unit tests for benchmark metric truth labels; no database required."""
from types import SimpleNamespace

from metrics import detected_seed_bugs, planted_bug_key


def row(method, path, request, expected, actual, verdict):
    item = SimpleNamespace(request=request, resp_status=actual, verdict=verdict)
    case = SimpleNamespace(expect={"status": expected}, request=request)
    endpoint = SimpleNamespace(method=method, path=path)
    return item, case, endpoint


def test_identifies_the_three_known_mock_bug_inputs():
    assert planted_bug_key(*row("POST", "/users", {"json": {"email": "a@b"}}, 400, 500, "bug")) == "missing_user_name"
    assert planted_bug_key(*row("GET", "/orders/{order_id}", {"auth_bypass": True}, 401, 200, "bug")) == "order_auth_bypass"
    assert planted_bug_key(*row("GET", "/users", {"params": {"page": -1}}, 400, 500, "bug")) == "negative_user_page"


def test_only_counts_a_seed_bug_when_rule_verdict_detected_it():
    rows = [
        row("POST", "/users", {"json": {"email": "a@b"}}, 400, 500, "bug"),
        row("GET", "/orders/{order_id}", {"auth_bypass": True}, 401, 200, "case_error"),
        row("GET", "/users", {"params": {"page": -1}}, 400, 500, "bug"),
    ]
    assert detected_seed_bugs(rows) == {"missing_user_name", "negative_user_page"}


def test_does_not_label_unrelated_bug_candidate_as_a_known_seed():
    unrelated = row("GET", "/products", {}, 200, 500, "bug")
    assert detected_seed_bugs([unrelated]) == set()


def test_auth_bug_requires_deliberate_credential_bypass():
    ordinary = row("GET", "/orders/{order_id}", {"auth_bypass": False}, 401, 200, "bug")
    assert planted_bug_key(*ordinary) is None
