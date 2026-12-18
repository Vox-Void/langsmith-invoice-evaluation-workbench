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
        "Block release. Resolve the flagged cases below."
        if blocked
        else "Keep human review in place. These synthetic results alone cannot justify release."
    )
    created = job.created.astimezone(UTC) if job.created.tzinfo else job.created
    left, right = IMPLEMENTATIONS[job.baseline], IMPLEMENTATIONS[job.candidate]
    lines = [
        "# Invoice review decision",
        "",
        f"**{reason}**",
        "",
        f"{left} → {right} · {scope} · {created:%d %b %Y %H:%M} UTC",
        "",
        (
            f"Frozen revision `{digest(job.manifest)[:16]}` · {len(result['cases'])} distinct cases · "
            f"{job.trials} trial(s) each · {job.state}"
        ),
        "",
        "## Candidate replay",
        "",
        (
            "Every candidate trial must qualify. Counts below use distinct cases. "
            "All decisions remain in shadow mode."
        ),
        "",
        "| Measure | Count | Rate | Case IDs |",
        "| --- | ---: | ---: | --- |",
    ]
    for name, numerator, denominator in [
        ("Bypass review", "automated", "cases"),
        ("Wrong auto-clearances", "wrong", "automated"),
        ("Valid invoices retained", "retained", "valid"),
    ]:
        ids = result[numerator]
        n, d = len(ids), len(result[denominator])
        lines.append(f"| {name} | {n}/{d} | {rate(n, d)} | {', '.join(ids) or '—'} |")
    lines += [
        "",
        "Wrong clearance rate, 95% Wilson interval · "
        + interval(len(result["wrong"]), len(result["automated"])),
        "",
        f"Policy conflicts · {', '.join(result['violation']) or 'None'}",
        "",
        f"Missing comparisons · {', '.join(result['missing']) or 'None'}",
        "",
        "## Comparison by case and trial",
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
    lines.extend(["", "## Cases to inspect", ""])
    for name in ("Regressed", "Still wrong", "Incomplete", "Improved"):
        keys = [f"{p.key[0]} (trial {p.trial})" for p in rows if p.change("all") == name]
        lines.append(f"- {name} on all five checks combined · {', '.join(keys) or 'None'}")
    return "\n".join(lines) + "\n"
