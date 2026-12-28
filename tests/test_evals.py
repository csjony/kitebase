from kitebase.evals import gate, markdown, score


def test_score():
    assert score(["a", "b"], ["a"]) == {"hit_at_1": 1.0, "recall_at_5": 1.0, "mrr_at_10": 1.0}
    assert score(["x", "y", "a"], ["a"])["mrr_at_10"] == 1 / 3
    assert score(["x"] * 6 + ["a"], ["a"])["recall_at_5"] == 0.0
    assert score([], ["a"]) == {"hit_at_1": 0.0, "recall_at_5": 0.0, "mrr_at_10": 0.0}


def report(h1=0.9, r5=1.0, mrr=0.93, leaks=0):
    m = {"hit_at_1": h1, "recall_at_5": r5, "mrr_at_10": mrr}
    return {
        "questions": 2,
        "modes": {"vector": m, "keyword": m, "hybrid": m},
        "leaks": leaks,
        "per_question": [{"q": "q", "expect": ["a"], "hybrid": {"recall_at_5": r5}}],
    }


TH = {"hybrid": {"recall_at_5": 0.95, "mrr_at_10": 0.85, "hit_at_1": 0.8}, "max_drop": 0.03, "max_leaks": 0}


def test_gate_passes_and_fails():
    assert gate(report(), TH, None) == []
    assert any("recall_at_5" in f for f in gate(report(r5=0.9), TH, None))
    assert any("leaked" in f for f in gate(report(leaks=1), TH, None))


def test_gate_catches_regressions_against_baseline():
    base = report(h1=0.95)
    fails = gate(report(h1=0.9), TH, base)
    assert fails and "dropped" in fails[0]


def test_markdown_lists_misses():
    md = markdown(report(r5=0.0), ["x"], None)
    assert "Gate: failed" in md and "Missed by hybrid" in md
