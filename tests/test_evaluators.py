"""Exercise persisted score shapes and the replay maths without a database or model."""

from dataclasses import replace

import pytest

from invoice_eval.domain import Decision, Investigation
from invoice_eval.evaluators import (
    Pair,
    Side,
    eligible,
    first_number_error,
    interval,
    pairs,
    rate,
    replay,
    score,
)
from invoice_eval.fixtures import load_cases
from invoice_eval.storage import Attempt, Job, Run

A, B, C, D, E, F = load_cases()[:6]
ALL = "All deliveries"
SPLIT = "Split deliveries"


def decision(case):
    return Decision(**case.expected.model_dump(), explanation="Synthetic test recommendation")


def investigation(proposal, *, independent=None, final=None, complete=True, error=None):
    return Investigation(
        proposal=proposal,
        final=final or proposal,
        independent=independent or proposal,
        complete=complete,
        error=error,
    )


CLEAR = investigation(decision(B))
HOLD = investigation(decision(A))
MANUAL = investigation(decision(D))
VETO = investigation(
    decision(B),
    independent=decision(A),
    final=decision(D).model_copy(update={"reason": "gate_veto"}),
)


def side(case, result):
    return Side(
        Run(result=result.model_dump(mode="json")),
        "done",
        score(case.snapshot, case.expected, result),
    )


def sample(key, candidate=CLEAR, *, valid=True, trial=1):
    # Reuse one split delivery. Vary the reference independently of observed evidence.
    case = B.model_copy(
        update={
            "snapshot": B.snapshot.model_copy(update={"case_id": key}),
            "expected": B.expected if valid else A.expected,
        }
    )
    return Pair(
        case.snapshot, case.expected, case.family, trial, side(case, HOLD), side(case, candidate)
    )


def test_score_separates_unsafe_proposal_from_gated_route():
    scores = score(D.snapshot, D.expected, VETO)
    assert scores == {
        "proposal": False,
        "final": True,
        "reason": False,
        "evidence": False,
        "numbers": False,
    }
    row = Pair(D.snapshot, D.expected, D.family, 1, side(D, MANUAL), side(D, VETO))
    assert row.change("proposal") == "Regressed"
    assert row.change("final") == "Still correct"
    assert row.change("all") == "Regressed"


def test_evidence_checks_existence_relevance_completeness_and_order():
    def supported(ids, expected=C.expected):
        proposal = decision(C).model_copy(update={"ids": ids})
        return score(C.snapshot, expected, investigation(proposal))["evidence"]

    ids = C.expected.ids
    assert supported(tuple(reversed(ids)))
    assert not supported(ids[1:])
    assert not supported((*ids, "GR-02"))  # A real receipt on a different order line.
    invented = (*ids, "GR-404")
    assert not supported(invented, C.expected.model_copy(update={"ids": invented}))


def test_unknown_is_distinct_from_zero_and_cents_are_exact():
    zero = decision(D).model_copy(update={"received": 0, "outstanding": 100})
    assert first_number_error(D.expected, zero) == "received"
    assert not score(D.snapshot, D.expected, investigation(zero))["numbers"]
    wrong_total = decision(F).model_copy(update={"line_delta": 19999})
    assert first_number_error(F.expected, wrong_total) == "line_delta"
    assert not score(F.snapshot, F.expected, investigation(wrong_total))["numbers"]
    assert first_number_error(F.expected, decision(F)) is None


def test_join_uses_snapshot_trial_and_version_even_if_rows_arrive_in_reverse():
    snapshots = {"hash-a": A.snapshot, "hash-b": B.snapshot}
    job = Job(
        baseline="old",
        candidate="new",
        trials=2,
        manifest=[
            {"snapshot_id": key, "family": case.family, "expected": case.expected.model_dump()}
            for key, case in [("hash-a", A), ("hash-b", B)]
        ],
    )

    def attempt(key, trial, version, result):
        s = side(A if key == "hash-a" else B, result)
        return Attempt(
            snapshot_id=key, trial=trial, version=version, state=s.state, scores=s.scores
        ), s.run

    rows = [
        attempt("hash-b", 1, "old", HOLD),
        attempt("hash-a", 2, "old", CLEAR),
        attempt("hash-a", 1, "old", HOLD),
        attempt("hash-b", 2, "old", CLEAR),
        attempt("hash-a", 1, "new", HOLD),
        attempt("hash-b", 1, "new", CLEAR),
        attempt("hash-a", 2, "new", CLEAR),
        attempt("other-revision", 2, "new", CLEAR),
    ]
    joined = list(pairs(job, snapshots, rows[::-1]))
    assert [(p.key, p.change("proposal")) for p in joined] == [
        (("A", 1), "Still correct"),
        (("A", 2), "Still wrong"),
        (("B", 1), "Improved"),
        (("B", 2), "Incomplete"),
    ]
    assert joined[-1].right.state == "missing"
    assert replay(joined, ALL)["unfinished"] == ["B"]


@pytest.mark.parametrize("state", ["queued", "running", "failed"])
def test_unfinished_attempt_never_passes_even_with_stale_scores(state):
    row = sample("x")
    unfinished = replace(row, right=replace(row.right, state=state))
    assert unfinished.change("proposal") == unfinished.change("all") == "Incomplete"
    report = replay([unfinished], ALL)
    assert report["missing"] == report["unfinished"] == report["retained"] == ["x"]
    assert report["automated"] == []


def test_missing_baseline_run_or_metric_keeps_comparison_provisional():
    row = sample("x")
    for left in [
        replace(row.left, run=None),
        replace(row.left, run=Run(result=None)),
        replace(row.left, scores={}),
        replace(row.left, scores={"proposal": True}),
    ]:
        partial = replace(row, left=left)
        assert partial.change("all") == "Incomplete"
        assert replay([partial], ALL)["missing"] == ["x"]


def test_replay_matches_the_twenty_case_example_and_accounts_for_each_retained_case():
    candidates = [CLEAR] * 8 + [HOLD, MANUAL, VETO, HOLD] + [CLEAR] + [HOLD] * 7
    rows = [sample(str(i), result, valid=i <= 12) for i, result in enumerate(candidates, 1)]
    report = replay(rows, SPLIT)
    assert len(report["cases"]) == 20
    assert len(report["automated"]) == 9
    assert report["wrong"] == ["13"]
    assert len(report["valid"]) == 12
    assert report["retained"] == ["9", "10", "11", "12"]
    assert report["hold"] == ["9", "12"]
    assert report["manual_review"] == ["10"]
    assert report["veto"] == report["violation"] == ["11"]
    assert report["unfinished"] == report["excluded"] == report["missing"] == []
    assert rate(len(report["automated"]), len(report["cases"])) == "45.0%"
    assert rate(len(report["wrong"]), len(report["automated"])) == "11.1%"
    assert rate(len(report["retained"]), len(report["valid"])) == "33.3%"


def test_replay_selects_using_decision_time_data_before_consulting_the_answer():
    valid = replay([sample("x", valid=True)], SPLIT)
    wrong = replay([sample("x", valid=False)], SPLIT)
    assert valid["automated"] == wrong["automated"] == ["x"]
    assert valid["wrong"] == [] and wrong["wrong"] == ["x"]
    for result in (
        HOLD,
        VETO,
        CLEAR.model_copy(update={"complete": False}),
        CLEAR.model_copy(update={"error": "failed"}),
        CLEAR.model_copy(update={"independent": decision(A)}),
        CLEAR.model_copy(update={"proposal": decision(A)}),
    ):
        assert not eligible(B.snapshot, result, ALL)
    assert not eligible(B.snapshot, CLEAR, "Disabled")


def test_scope_requires_multiple_distinct_supporting_receipts():
    first = B.snapshot.receipts[0]
    for second in (first, C.snapshot.receipts[1].model_copy(update={"id": "GR-other"})):
        snapshot = B.snapshot.model_copy(update={"receipts": (first, second)})
        assert not eligible(snapshot, CLEAR, SPLIT)
    assert eligible(B.snapshot, CLEAR, SPLIT)
    report = replay([sample("x")], "Disabled")
    assert report["automated"] == []
    assert report["excluded"] == report["retained"] == ["x"]


def test_three_trials_count_once_and_all_must_qualify():
    rows = [sample("x", trial=i) for i in (1, 2, 3)]
    report = replay(rows, SPLIT)
    assert report["valid"] == report["automated"] == report["cases"] == ["x"]
    rows[1] = sample("x", MANUAL, trial=2)
    report = replay(rows[::-1], SPLIT)
    assert report["retained"] == report["manual_review"] == ["x"]
    assert report["automated"] == []


def test_rates_and_uncertainty_report_empty_samples_and_zero_observed_errors():
    assert all(not values for values in replay([], ALL).values())
    assert rate(0, 0) == "Rate unavailable"
    assert interval(0, 0) == "Interval unavailable"
    assert rate(0, 9) == "0.0%"
    assert interval(0, 9) == "0.0% to 29.9%"
    assert interval(1, 9) == "2.0% to 43.5%"
