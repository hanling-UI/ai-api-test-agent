"""固定归因基准评测（离线，不需要数据库/网络）。

样本：eval/fixtures/verdict_cases.json（人工标注，见文件内 note）。
指标定义（写进报告时必须带分母与范围）：
- 归因准确率 = 自动 verdict 与人工标签一致 / 样本总数
- 规则命中率 = 预期规则出现在 rule_hits / 样本总数
- 缺陷召回   = 判为 bug 且人工为 bug / 人工为 bug 的样本
- 误报率     = 判为 bug 但人工不是 bug / 判为 bug 的总数
- 需复核率   = needs_review 为真 / 样本总数
- 证据完整率 = rule_hits 与 evidence 均非空 / 样本总数
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.triage_layers import classify

ROOT = Path(__file__).resolve().parent
FIXTURE = ROOT / "fixtures" / "verdict_cases.json"
OUT = ROOT / "results" / "triage_eval.json"


def main() -> int:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    cases = data["cases"]
    preds = []
    for c in cases:
        v = classify(case_name=c["id"], **c["input"])
        preds.append({"id": c["id"], "category": c["category"],
                      "expected": c["expected_verdict"], "predicted": v["verdict"],
                      "expected_rule": c["expected_rule"],
                      "rules": [r["rule"] for r in v["rule_hits"]],
                      "needs_review": v["needs_review"],
                      "evidence_ok": bool(v["evidence"]) and bool(v["rule_hits"])})

    n = len(preds)
    correct = sum(1 for p in preds if p["expected"] == p["predicted"])
    rule_ok = sum(1 for p in preds if p["expected_rule"] in p["rules"])
    exp_bug = [p for p in preds if p["expected"] == "bug"]
    pred_bug = [p for p in preds if p["predicted"] == "bug"]
    recall = (sum(1 for p in exp_bug if p["predicted"] == "bug") / len(exp_bug)) if exp_bug else 0.0
    fp = [p for p in pred_bug if p["expected"] != "bug"]
    fp_rate = (len(fp) / len(pred_bug)) if pred_bug else 0.0
    review_rate = sum(1 for p in preds if p["needs_review"]) / n
    evidence_rate = sum(1 for p in preds if p["evidence_ok"]) / n
    by_cat = Counter()
    by_cat_ok = Counter()
    for p in preds:
        by_cat[p["category"]] += 1
        if p["expected"] == p["predicted"]:
            by_cat_ok[p["category"]] += 1

    result = {
        "date": date.today().isoformat(),
        "fixture": str(FIXTURE.relative_to(ROOT.parent)).replace("\\", "/"),
        "fixture_version": data.get("version"),
        "sample_size": n,
        "verdict_accuracy": round(correct / n, 4),
        "rule_match_rate": round(rule_ok / n, 4),
        "defect_recall": round(recall, 4),
        "false_positive_rate": round(fp_rate, 4),
        "needs_review_rate": round(review_rate, 4),
        "evidence_completeness": round(evidence_rate, 4),
        "per_category": {cat: {"n": by_cat[cat], "accuracy": round(by_cat_ok[cat] / by_cat[cat], 4)}
                         for cat in sorted(by_cat)},
        "failures": [p for p in preds if p["expected"] != p["predicted"]],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"样本数 {n} | 归因准确率 {result['verdict_accuracy']:.1%} | 规则命中率 {result['rule_match_rate']:.1%}")
    print(f"缺陷召回 {result['defect_recall']:.1%} | 误报率 {result['false_positive_rate']:.1%} "
          f"| 需复核率 {result['needs_review_rate']:.1%} | 证据完整率 {result['evidence_completeness']:.1%}")
    for cat, v in result["per_category"].items():
        print(f"  {cat:<22} n={v['n']:<3} acc={v['accuracy']:.1%}")
    if result["failures"]:
        print("失败样本：")
        for f in result["failures"]:
            print(f"  {f['id']}: expected={f['expected']} predicted={f['predicted']} rules={f['rules']}")
    print("已写入", OUT)
    return 0 if not result["failures"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
