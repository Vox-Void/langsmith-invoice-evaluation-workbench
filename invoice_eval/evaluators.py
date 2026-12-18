"""Compare immutable examples by ID and trial. Replay never selects using labels."""

from collections import defaultdict
from dataclasses import dataclass
from math import sqrt

from .domain import Investigation, Reference, Snapshot
from .storage import Attempt, Job, Run

SCORER_VERSION = "exact-v1"
NUMERIC = ("invoice_qty", "received", "outstanding", "unit_delta", "line_delta")
METRICS = {
    "proposal": "Agent recommendation",
    "final": "Decision after policy check",
    "reason": "Primary reason",
    "evidence": "Supporting documents",
    "numbers": "Quantities & cents",
    "all": "All five checks",
}
CHANGES = ("Improved", "Regressed", "Still wrong", "Still correct", "Incomplete")


def document_ids(snapshot):
    ids = {snapshot.invoice.id, *(r.id for r in snapshot.receipts), *(p.id for p in snapshot.history)}
    if snapshot.order:
        ids.add(snapshot.order.id)
    return ids


def first_number_error(expected, proposal):
    return next((k for k in NUMERIC if getattr(expected, k) != getattr(proposal, k)), None)


def score(snapshot: Snapshot, expected: Reference, result: Investigation) -> dict[str, bool]:
    p = result.proposal
    return {
        "proposal": p.route == expected.route,
        "final": result.final.route == expected.route,
        "reason": p.reason == expected.reason,
        "evidence": sorted(p.ids) == sorted(expected.ids) and set(p.ids) <= document_ids(snapshot),
        "numbers": first_number_error(expected, p) is None,
    }


@dataclass(frozen=True)
class Side:
    run: Run | None
    state: str
    scores: dict | None

    def passed(self, metric):
        if self.state != "done" or not self.scores or not self.run or not self.run.result:
            return None
        if metric == "all":
            if self.scores.keys() != METRICS.keys() - {"all"} or not all(
                isinstance(value, bool) for value in self.scores.values()
            ):
                return None
            return all(self.scores.values())
        value = self.scores.get(metric)
        return value if isinstance(value, bool) else None


@dataclass(frozen=True)
class Pair:
    snapshot: Snapshot
    expected: Reference
    family: str
    trial: int
    left: Side
    right: Side

    @property
    def key(self):
        return self.snapshot.case_id, self.trial

    def change(self, metric):
        a, b = self.left.passed(metric), self.right.passed(metric)
        if a is None or b is None:
            return "Incomplete"
        if a == b:
            return "Still correct" if a else "Still wrong"
        return "Improved" if b else "Regressed"


def pairs(job: Job, snapshots: dict[str, Snapshot], rows: list[tuple[Attempt, Run | None]]):
    indexed = {(a.snapshot_id, a.trial, a.version): Side(run, a.state, a.scores) for a, run in rows}
    for item in job.manifest:
        key = item["snapshot_id"]
        for trial in range(1, job.trials + 1):
            yield Pair(
                snapshots[key],
                Reference.model_validate(item["expected"]),
                item["family"],
                trial,
                *(
                    indexed.get((key, trial, v), Side(None, "missing", None))
                    for v in (job.baseline, job.candidate)
                ),
            )


def eligible(snapshot: Snapshot, result: Investigation, scope: str) -> bool:
    if not (
        result.complete
        and not result.error
        and result.proposal.route == result.independent.route == result.final.route == "clear_check"
    ):
        return False
    matching = {r.id for r in snapshot.receipts} & set(result.independent.ids)
    return scope == "All deliveries" or (scope == "Split deliveries" and len(matching) > 1)


def replay(rows: list[Pair], scope: str) -> dict[str, list[str]]:
    """Require every trial to qualify. Count a case just once even on three trials."""
    groups = defaultdict(list)
    for row in rows:
        groups[row.snapshot.case_id].append(row)
    report = {
        k: []
        for k in (
            "cases",
            "automated",
            "wrong",
            "valid",
            "retained",
            "hold",
            "manual_review",
            "veto",
            "excluded",
            "missing",
            "unfinished",
            "violation",
        )
    }
    for key, group in groups.items():
        report["cases"].append(key)
        results = [r.right.run.investigation for r in group if r.right.run and r.right.run.result]
        if any(r.change("all") == "Incomplete" for r in group):
            report["missing"].append(key)
        incomplete = any(r.right.passed("all") is None for r in group)
        auto = not incomplete and all(
            eligible(r.snapshot, result, scope) for r, result in zip(group, results, strict=True)
        )
        if any(r.proposal.route == "clear_check" and r.final.route != "clear_check" for r in results):
            report["violation"].append(key)
        if auto:
            report["automated"].append(key)

        # Evaluate outcomes only after selecting this case.
        valid = group[0].expected.route == "clear_check"
        if valid:
            report["valid"].append(key)
        if auto and not valid:
            report["wrong"].append(key)
        if valid and not auto:
            report["retained"].append(key)
            if incomplete:
                reason = "unfinished"
            elif any(
                r.final.reason == "gate_veto"
                or (r.proposal.route == "clear_check" and r.final.route != "clear_check")
                for r in results
            ):
                reason = "veto"
            elif any(r.final.route == "manual_review" for r in results):
                reason = "manual_review"
            elif any(r.final.route == "hold" for r in results):
                reason = "hold"
            else:
                reason = "excluded"
            report[reason].append(key)
    return report


def rate(n, d):
    return f"{100 * n / d:.1f}%" if d else "Rate unavailable"


def interval(n, d):
    """Wilson score interval, descriptive only for these synthetic cases."""
    if not d:
        return "Interval unavailable"
    z = 1.96
    p = n / d
    center = (p + z * z / (2 * d)) / (1 + z * z / d)
    half = z * sqrt((p * (1 - p) + z * z / (4 * d)) / d) / (1 + z * z / d)
    return f"{max(0, center - half):.1%} to {min(1, center + half):.1%}"
