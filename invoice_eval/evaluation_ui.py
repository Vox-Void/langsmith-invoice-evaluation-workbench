"""Streamlit comparisons, replay and investigation screens."""

from collections import Counter

import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from .evaluators import CHANGES, METRICS, first_number_error, interval, rate, replay
from .experiments import IMPLEMENTATIONS, SCOPES, comparison, dataset, enqueue
from .report import decision_record
from .storage import Job, Review, uid
from .views import (
    ROUTES,
    available_versions,
    decision_panel,
    events,
    human,
    review_form,
    sources,
    state,
    title,
    value,
)


def _launcher(engine):
    versions = available_versions()
    with st.container(border=True):
        a, b, c, d = st.columns([1.45, 1, 1, 0.7])
        scope = a.selectbox("Dataset · v1", list(SCOPES), index=1, format_func=SCOPES.get)
        left = b.selectbox("Baseline", versions, format_func=IMPLEMENTATIONS.get)
        right = c.selectbox("Candidate", versions, index=1, format_func=IMPLEMENTATIONS.get)
        trials = d.selectbox("Trials", [1, 3])
        with Session(engine) as session:
            cases = dataset(session, scope)
        if not cases:
            st.info("Add a confirmed correction to the regression set first.")
            return
        options = {c.snapshot.case_id: c for c in cases}
        x, y = st.columns([3, 1], vertical_alignment="bottom")
        subset = x.multiselect(
            f"Choose cases ({len(cases)} available)",
            list(options),
            placeholder="All cases in this dataset",
            key="scope_" + scope,
        )
        cases = [options[k] for k in subset] if subset else cases
        if "live" in (left, right):
            st.warning(
                "Your provider may charge for live runs. You can run up to six trials in total, including repeats. Each trial can make up to ten model calls."
            )
        token = state.setdefault("job_token", uid())
        if y.button("Run comparison", type="primary", icon=":material/play_arrow:", width="stretch"):
            try:
                with Session(engine) as session, session.begin():
                    enqueue(session, token, scope, cases, left, right, trials)
            except ValueError as exc:
                st.error(str(exc))
            else:
                state.job = token
                state.job_token = uid()
                state.pop("job_select", None)
                state.pop("detail", None)
                st.rerun()


def _selected(engine):
    with Session(engine) as session:
        jobs = {j.id: j for j in session.scalars(select(Job).order_by(Job.created.desc()))}
        if not jobs:
            st.info("Run a comparison to get started.")
            return None, []

        def label(key):
            j = jobs[key]
            return (
                f"{j.dataset}　 {IMPLEMENTATIONS[j.baseline]} → {IMPLEMENTATIONS[j.candidate]}"
                f"　 {j.created:%d %b %H:%M:%S} UTC · {j.state}"
            )

        if state.get("job_select") not in jobs:
            state.job_select = state.job if state.get("job") in jobs else next(iter(jobs))
        state.job = st.selectbox("Saved comparisons", list(jobs), format_func=label, key="job_select")
        job = jobs[state.job]
        rows = comparison(session, job)
    return job, rows


def _progress(job, rows):
    attempts = [s for row in rows for s in (row.left, row.right)]
    done = sum(s.state == "done" for s in attempts)
    failed = sum(s.state == "failed" for s in attempts)
    missing = sum(p.change("all") == "Incomplete" for p in rows)
    text = f"{done}/{len(attempts)} completed · {failed} failed · {len(job.manifest)} distinct cases"
    if job.state in ("queued", "running"):
        st.progress((done + failed) / len(attempts), text=text)
        st.caption(
            "Waiting for the worker to start."
            if job.state == "queued"
            else "Results update as each run finishes."
        )
    else:
        st.caption(text)
    if missing:
        st.warning(
            f"Provisional results. We’re missing results for {missing} of {len(rows)} comparisons. Release is on hold."
        )


def _go(key):
    state.detail = key
    state.page = "investigate"


def _observed(side, metric):
    if not side.run or not side.run.result:
        return human(side.state)
    result = side.run.investigation
    proposal = result.proposal
    if metric == "final":
        return ROUTES[result.final.route]
    if metric == "reason":
        return human(proposal.reason)
    if metric == "numbers":
        return f"{value(proposal.received)} received · {value(proposal.line_delta)}¢ Δ"
    if metric == "evidence":
        return ", ".join(proposal.ids) or "No documents cited"
    if metric == "all":
        return f"{sum(side.scores.values())}/5 checks" if side.scores else human(side.state)
    return ROUTES[proposal.route]


def _results(job, rows):
    a, b = st.columns([1, 2], vertical_alignment="bottom")
    metric = a.selectbox("Comparison metric", list(METRICS), format_func=METRICS.get)
    counts = Counter(p.change(metric) for p in rows)
    passed = [
        sum(side.passed(metric) is True for side in sides)
        for sides in ([r.left for r in rows], [r.right for r in rows])
    ]
    b.markdown(
        f"Baseline passed **{passed[0]}/{len(rows)}**. Candidate passed **{passed[1]}/{len(rows)}**. Select a count to see the cases."
    )
    k = f"filter_{job.id}_{metric}"
    for col, name in zip(st.columns(6), ["All", *CHANGES], strict=True):
        n = len(rows) if name == "All" else counts[name]
        if col.button(
            f"**{n}**  \n{name}",
            key=k + name,
            type="primary" if state.get(k, "All") == name else "secondary",
            width="stretch",
        ):
            state[k] = name
            st.rerun()
    visible = [p for p in rows if state.get(k, "All") in ("All", p.change(metric))]
    if not visible:
        st.caption("No results match this filter.")
        return
    start = 0
    if len(visible) > 10:
        start = st.selectbox(
            "Page",
            list(range(0, len(visible), 10)),
            format_func=lambda x: f"{x + 1} to {min(x + 10, len(visible))} of {len(visible)}",
        )
    widths = [1, 1.55, 1.55, 1.25, 1]
    for col, header in zip(
        st.columns(widths),
        ["Case", "Baseline", "Candidate", "Change", ""],
        strict=True,
    ):
        col.caption(header)
    for p in visible[start : start + 10]:
        a, b, c, d, e = st.columns(widths, vertical_alignment="center")
        a.write(p.key[0] + (f" · T{p.trial}" if job.trials > 1 else ""))
        for col, side in [(b, p.left), (c, p.right)]:
            icon = {True: "✓　", False: "×　", None: ""}[side.passed(metric)]
            col.write(f"{icon}{_observed(side, metric)}")
        d.write(p.change(metric))
        e.button(
            "Inspect",
            key=f"inspect_{job.id}_{p.key}",
            on_click=_go,
            args=(p.key,),
            icon=":material/arrow_forward:",
            icon_position="right",
        )


def _replay(job, rows):
    st.subheader("Automation replay")
    scope = st.segmented_control(
        "Policy",
        ["Split deliveries", "All deliveries", "Review everything"],
        default="Split deliveries",
        required=True,
    )
    st.caption(
        "This preview leaves the queue unchanged. An invoice can skip review only if the agent recommends clearing it and the policy checks agree every time. A split delivery needs at least two matching receipts."
    )
    report = replay(rows, scope)
    for col, (name, n, d) in zip(
        st.columns(3),
        [
            ("Would skip review", "automated", "cases"),
            ("Cleared by mistake", "wrong", "automated"),
            ("Valid invoices still reviewed", "retained", "valid"),
        ],
        strict=True,
    ):
        a, b = len(report[n]), len(report[d])
        col.metric(f"{name} · {a}/{b}", rate(a, b))
        col.caption("Cases · " + (", ".join(report[n]) or "None"))
    blocked = report["wrong"] or report["violation"] or report["missing"]
    if blocked:
        st.error(
            "Release blocked · "
            + " · ".join(
                f"{label} {', '.join(report[key])}"
                for label, key in [
                    ("Cleared by mistake", "wrong"),
                    ("Policy conflict", "violation"),
                    ("Missing", "missing"),
                ]
                if report[key]
            )
        )
    else:
        st.info(
            "Keep reviewing invoices for now. These examples can’t tell us how often a real invoice would be cleared by mistake."
        )
    st.caption(
        "Wrong clearance rate · 95% Wilson interval · "
        + interval(len(report["wrong"]), len(report["automated"]))
    )
    with st.expander("Why did these invoices still need review?"):
        for name, label in [
            ("hold", "Hold"),
            ("manual_review", "Manual review"),
            ("veto", "Policy check stopped clearance"),
            ("excluded", "Outside policy"),
            ("unfinished", "Missing result"),
        ]:
            st.write(f"{label} · {len(report[name])} · {', '.join(report[name]) or 'None'}")
    st.download_button(
        "Download decision record",
        decision_record(job, rows, scope),
        file_name=f"invoice-replay-{job.id[:12]}.md",
        mime="text/markdown",
        icon=":material/download:",
        on_click="ignore",
    )


def _scorecard(engine, job, rows):
    with st.expander("Scorecard by scenario & run details"):
        overview = []
        runs = []
        for family in sorted({p.family for p in rows}):
            group = [p for p in rows if p.family == family]
            for side, version in [("left", job.baseline), ("right", job.candidate)]:
                sides = [getattr(p, side) for p in group]
                overview.append(
                    {
                        "Scenario": human(family),
                        "Version": IMPLEMENTATIONS[version],
                        "Cases": len({p.key[0] for p in group}),
                        "Trials": len(sides),
                        **{
                            name: sum(s.passed(key) is True for s in sides)
                            for key, name in METRICS.items()
                        },
                    }
                )
                runs.extend(s.run for s in sides if s.run)
        st.caption("Each column shows how many runs passed that check. Repeat runs count separately.")
        st.dataframe(overview, hide_index=True)
        errors = Counter(r.error for r in runs if r.error)
        results = [r.investigation for r in runs if r.result]
        timeouts = sum(any(e.result["status"] == "timeout" for e in i.events) for i in results)
        st.write(
            f"Lookup timeouts {timeouts} · Model timeouts {errors['model_timeout']} · "
            f"Budget exhausted {errors['budget_exhausted']} · Invalid outputs {errors['invalid_output']}"
        )
        with Session(engine) as session:
            ratings = Counter(
                session.scalars(select(Review.rating).where(Review.run_id.in_([r.id for r in runs])))
            )
        st.write(
            f"Explanation ratings · Didn’t help ({ratings[0]}) · Had to reopen the documents ({ratings[1]}) · Knew what to do next ({ratings[2]})"
        )
        st.json(job.versions, expanded=False)
        if job.remote_ids and "dataset_id" in job.remote_ids:
            st.json(
                {k: v for k, v in job.remote_ids.items() if k != "trace_destination"}, expanded=False
            )
        st.json(job.manifest, expanded=False)


def evaluation(engine):
    title("Run evaluation", "Each version sees the same set of sample invoices.")
    _launcher(engine)
    job, rows = _selected(engine)
    if not job:
        return
    _progress(job, rows)
    if job.state in ("queued", "running"):

        @st.fragment(run_every=2)
        def watch():
            with Session(engine) as session:
                current = session.get(Job, job.id)
                completed = sum(
                    s.state in ("done", "failed")
                    for p in comparison(session, current)
                    for s in (p.left, p.right)
                )
            previous = sum(s.state in ("done", "failed") for p in rows for s in (p.left, p.right))
            if current.state != job.state or completed != previous:
                st.rerun()

        watch()
    with st.container(border=True):
        _results(job, rows)
    with st.container(border=True):
        _replay(job, rows)
    _scorecard(engine, job, rows)


def _symptom(side, expected):
    if not side.run or not side.run.result:
        return "No result · " + side.state
    result = side.run.investigation
    if result.error:
        return human(result.error)
    p = result.proposal
    receipts = [e for e in result.events if e.name == "list_receipts"]
    if receipts and receipts[-1].result["next_page"]:
        ids = ", ".join(r["id"] for e in receipts for r in e.result["records"])
        return f"The agent saw only {ids}. It stopped before reading page {receipts[-1].result['next_page']}."
    if field := first_number_error(expected, p):
        return f"{human(field)} · observed {value(getattr(p, field))}, expected {value(getattr(expected, field))}."
    if set(p.ids) != set(expected.ids):
        return "Evidence differs · " + ", ".join(sorted(set(p.ids) ^ set(expected.ids)))
    if p.route != expected.route or p.reason != expected.reason:
        return f"The agent chose {ROUTES[p.route]} ({human(p.reason).lower()}). The expected decision was {ROUTES[expected.route]} ({human(expected.reason).lower()})."
    if result.final.route != expected.route:
        return "The policy check changed the agent’s decision."
    return "All five checks match the expected result." if side.passed("all") else "Incomplete score."


def investigation(engine):
    title("Failure investigation", "Compare the evidence and correct a decision")
    job, rows = _selected(engine)
    if not rows:
        return
    keys = [p.key for p in rows]
    default = next((p.key for p in rows if p.change("all") != "Still correct"), keys[0])
    if state.get("detail") not in keys:
        state.detail = default
    selected = st.selectbox(
        "Case and trial",
        keys,
        index=keys.index(state.detail),
        format_func=lambda key: f"Case {key[0]} · Trial {key[1]}",
        key=f"pick_{job.id}",
    )
    state.detail = selected
    p = rows[keys.index(selected)]
    ref = p.expected
    st.write(f"**{p.snapshot.invoice.id}** · {p.snapshot.note}")
    st.info(
        f"Expected · {ROUTES[ref.route]} · {human(ref.reason)} · {value(ref.received)} received · "
        f"{value(ref.outstanding)} outstanding · {', '.join(ref.ids)}"
    )
    a, b, c = st.columns(3)
    with a:
        sources(p.snapshot)
        with st.expander("Saved records and expected result"):
            st.json(p.snapshot.model_dump(mode="json"))
            st.json(ref.model_dump(mode="json"))
    choices = {}
    for col, side, name in [(b, p.left, "Baseline"), (c, p.right, "Candidate")]:
        with col:
            if side.run:
                decision_panel(side.run, name)
                st.caption(_symptom(side, ref))
                with st.expander("Tool events · " + name):
                    events(side.run)
                if side.run.status != "running":
                    choices[name] = side.run
            else:
                st.warning(f"{name} · {side.state}")
    if choices:
        st.subheader("Review this run")
        target = st.radio(
            "Version",
            list(choices),
            horizontal=True,
            label_visibility="collapsed",
            key=f"target_{job.id}_{selected}",
        )
        review_form(engine, p.snapshot, choices[target])
