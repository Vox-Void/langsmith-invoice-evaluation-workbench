"""A portable decision record with no reviewer text, credentials or trace links."""

from collections import Counter
from datetime import UTC

from .evaluators import CHANGES, METRICS, interval, rate, replay
from .experiments import IMPLEMENTATIONS
from .storage import digest


def decision_record(job, rows, scope):
    result = replay(rows, scope)
    blocked = result["wrong"] or result["violation"] or result["missing"]
    reason = (
        "Block release until you’ve checked the flagged cases below."
        if blocked
        else "Keep reviewing invoices for now. These examples can’t tell us how often a real invoice would be cleared by mistake."
    )
    created = job.created.astimezone(UTC) if job.created.tzinfo else job.created
    left, right = IMPLEMENTATIONS[job.baseline], IMPLEMENTATIONS[job.candidate]
    count = len(result["cases"])
    cases = "1 case" if count == 1 else f"{count} cases"
    trials = "1 trial" if job.trials == 1 else f"{job.trials} trials"
    lines = [
        "# Invoice review decision",
        "",
        f"**{reason}**",
        "",
        f"{left} → {right} · {scope} · {created:%d %b %Y %H:%M} UTC",
        "",
        f"{cases} · {trials} per case · {job.state.capitalize()} · Dataset version `{digest(job.manifest)[:16]}`",
        "",
        "## Which invoices would skip review?",
        "",
        (
            "Each invoice counts once. To skip review, it has to qualify on every run "
            "of the candidate version. This preview leaves the review queue unchanged."
        ),
        "",
        "| Measure | Count | Rate | Case IDs |",
        "| --- | ---: | ---: | --- |",
    ]
    for name, numerator, denominator in [
        ("Would skip review", "automated", "cases"),
        ("Cleared by mistake", "wrong", "automated"),
        ("Valid invoices still reviewed", "retained", "valid"),
    ]:
        ids = result[numerator]
        n, d = len(ids), len(result[denominator])
        lines.append(f"| {name} | {n}/{d} | {rate(n, d)} | {', '.join(ids) or 'None'} |")
    lines += [
        "",
        "Estimated error rate for invoices that skip review (95% Wilson interval) · "
        + interval(len(result["wrong"]), len(result["automated"])),
        "",
        f"Policy conflicts · {', '.join(result['violation']) or 'None'}",
        "",
        f"Missing comparisons · {', '.join(result['missing']) or 'None'}",
        "",
        "## How did the two versions compare?",
        "",
        "Each trial counts separately here.",
        "",
        "| Metric | Baseline passes | Candidate passes | " + " | ".join(CHANGES) + " |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for metric, label in METRICS.items():
        changes = Counter(pair.change(metric) for pair in rows)
        a = sum(pair.left.passed(metric) is True for pair in rows)
        b = sum(pair.right.passed(metric) is True for pair in rows)
        counts = " | ".join(str(changes[name]) for name in CHANGES)
        lines.append(f"| {label} | {a}/{len(rows)} | {b}/{len(rows)} | {counts} |")
    lines.extend(
        ["", "## Results by case", "", "A case passes if it gets all five checks right.", ""]
    )
    for name in ("Regressed", "Still wrong", "Incomplete", "Improved"):
        keys = [
            f"{p.key[0]} (trial {p.trial})" if job.trials > 1 else p.key[0]
            for p in rows
            if p.change("all") == name
        ]
        lines.append(f"- **{name}** · {', '.join(keys) or 'None'}")
    return "\n".join(lines) + "\n"
