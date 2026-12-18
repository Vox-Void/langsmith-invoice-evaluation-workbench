"""Presentation shared between queue and investigation."""

import os
from datetime import UTC
from html import escape

import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import remote
from .domain import Reference
from .evaluators import document_ids
from .experiments import IMPLEMENTATIONS
from .reviews import promote, retry, submit
from .storage import Attempt, Document, Feedback, QueueItem, Review, Run, now, uid

state = st.session_state
ROUTES = {"clear_check": "Clear check", "hold": "Hold", "manual_review": "Manual review"}


def human(key):
    return key.replace("_", " ").capitalize()


def value(n):
    return "Unknown" if n is None else str(n)


def money(n):
    return f"R{n / 100:,.2f}" if n is not None else "Unknown"


def age(run):
    start = run.started if run.started.tzinfo else run.started.replace(tzinfo=UTC)
    minutes = max(0, int((now() - start).total_seconds() / 60))
    if minutes >= 1440:
        return f"{minutes // 1440}d"
    return f"{minutes // 60}h" if minutes >= 60 else f"{minutes}m"


def tag(route):
    return f'<span class="tag {route}">{ROUTES[route]}</span>'


def title(name, context):
    st.html(
        f'<div class="head"><h1>{escape(name)}</h1><span class="muted">{escape(context)}</span></div>'
    )


def sources(snap):
    inv, po = snap.invoice, snap.order
    lines = [
        f'<div class="row"><div><b>{inv.id}</b> · Invoice<br><small>{inv.qty} × {money(inv.unit_cents)}</small></div><b>{money(inv.qty * inv.unit_cents)}</b></div>'
    ]
    if po:
        lines.append(
            f'<div class="row"><div><b>{po.id}</b> · Order line {po.line}<br><small>{po.qty} × {money(po.unit_cents)}</small></div><b>{money(po.qty * po.unit_cents)}</b></div>'
        )
    else:
        lines.append('<div class="row">Order unavailable</div>')
    lines.append('<div class="eyebrow" style="margin-top:18px">Goods receipts</div>')
    if snap.receipt_status != "ok":
        lines.append('<div class="note alert">We couldn’t confirm how many units arrived.</div>')
    elif not snap.receipts:
        lines.append('<div class="row">No receipt records</div>')
    for r in snap.receipts:
        status = "Posted" if r.posted else "Unposted"
        if r.posted_at > snap.as_of:
            status = "After snapshot"
        lines.append(
            f'<div class="row"><div><b>{r.id}</b> · {status}<br><small>{r.order_id} / line {r.line} · {r.supplier}</small></div><b>{r.qty} units</b></div>'
        )
    for p in snap.history:
        lines.append(
            f'<div class="row"><div><b>{p.id}</b> · Prior invoice<br><small>{p.supplier} · {p.number}</small></div>{p.currency}</div>'
        )
    st.html(
        f'<div class="panel"><div class="topline">Source documents <span class="muted">{snap.as_of:%d %b %Y}</span></div>{"".join(lines)}</div>'
    )


def decision_panel(run, label):
    result = run.investigation
    if not result:
        st.warning(f"{label} · {run.error or run.status}")
        return
    p, final = result.proposal, result.final
    cites = "".join(f'<span class="cite">{escape(i)}</span>' for i in p.ids) or "No documents cited"
    pct = max(0, min(100, 100 * (p.received or 0) / max(1, p.invoice_qty)))
    quantities = "".join(
        f'<div><span class="muted">{key}</span><b class="big">{value(n)}</b></div>'
        for key, n in (
            ("Invoiced", p.invoice_qty),
            ("Received", p.received),
            ("Missing", p.outstanding),
        )
    )
    extra = ""
    if p.findings:
        extra += (
            '<div class="muted">Also found · ' + escape(", ".join(map(human, p.findings))) + "</div>"
        )
    if final != p:
        extra += f'<div class="note alert">{escape(final.explanation)} Independent check · {ROUTES[result.independent.route]} ({value(result.independent.received)} received).</div>'
    st.html(f"""<div class="panel"><div class="topline">{escape(label)} {tag(p.route)}</div>
        <div class="muted">{escape(human(p.reason))} · {IMPLEMENTATIONS[run.version]}</div>
        <div class="metricgrid">{quantities}</div><div class="line"><i style="width:{pct}%"></i></div>
        <div class="note">{escape(p.explanation)}</div>
        <div class="eyebrow" style="margin:15px 0 4px">Cited evidence</div>{cites}
        <div class="row" style="margin-top:9px"><b>After the policy check</b>{tag(final.route)}</div>{extra}</div>""")


def events(run):
    result = run.investigation
    if result:
        st.caption(
            f"{len(result.events)} tool calls · {result.model_calls} model calls · "
            f"{value(result.tokens)} tokens · {run.elapsed_ms} ms"
        )
        for idx, event in enumerate(result.events, 1):
            data = event.result
            ids = ", ".join(i["id"] for i in data["records"]) or "No records"
            status = (
                "complete"
                if data["complete"]
                else data["status"]
                if data["status"] != "ok"
                else "more pages"
            )
            st.markdown(f"**{idx}. {human(event.name)}** · {ids} · {status}")
        st.json(result.model_dump(mode="json"), expanded=False)
    st.caption(f"Local attempt {run.id}")
    st.json({k: v for k, v in run.versions.items() if k != "trace_destination"}, expanded=False)
    if run.remote_id:
        st.caption(f"Trace {run.remote_id}")
        if not remote.matches_destination(run.versions):
            st.caption("Use the original tracing configuration to open this trace.")
            return
        if st.button("Find private trace", key=f"trace_{run.id}"):
            try:
                url = remote.trace_url(run.remote_id, session_id=run.versions.get("experiment_id"))
            except Exception:  # noqa: BLE001 - a private link is optional during an outage
                url = None
            if url:
                st.link_button("Open in LangSmith", url)
            else:
                st.warning("Trace link unavailable. Check the project and run ID.")


def available_versions():
    return [
        v
        for v in IMPLEMENTATIONS
        if v != "live" or (os.getenv("OPENAI_API_KEY") and os.getenv("OPENAI_MODEL"))
    ]


def _correction(snap, run):
    default = run.investigation.independent if run.result else None
    st.caption(
        "We’ve filled in the details from the policy check. Compare them with the original documents before saving."
        if default
        else "Use the original documents to fill in the details below."
    )
    a, b = st.columns(2)
    route = a.selectbox(
        "What should happen?",
        list(ROUTES),
        index=list(ROUTES).index(default.route) if default else 2,
        format_func=ROUTES.get,
    )
    reason = b.text_input("Reason code", value=default.reason if default else "")
    available = sorted(document_ids(snap))
    ids = st.multiselect(
        "Supporting documents", available, default=list(default.ids) if default else []
    )
    a, b, c = st.columns(3)
    received = a.number_input(
        "Received units",
        min_value=0,
        step=1,
        value=default.received if default else None,
        placeholder="Unknown",
    )
    unit = b.number_input(
        "Price difference per unit (cents)", step=1, value=default.unit_delta if default else None
    )
    line = c.number_input(
        "Price difference for this line (cents)",
        step=1,
        value=default.line_delta if default else None,
    )
    disputed = st.checkbox("Ask another reviewer to check this decision")
    return Reference(
        route=route,
        reason=reason.strip(),
        ids=tuple(sorted(ids)),
        invoice_qty=snap.invoice.qty,
        received=received,
        unit_delta=unit,
        line_delta=line,
        outstanding=None if received is None else max(snap.invoice.qty - received, 0),
    ), disputed


def review_form(engine, snap, run):
    seen_key = f"seen_{run.id}"
    if state.get(seen_key, run.review_revision) != run.review_revision:
        st.warning("Someone else reviewed this invoice. Check their decision before saving yours.")
    state[seen_key] = run.review_revision
    if run.status == "running":
        st.info("The agent is checking the invoice.")
        return
    with Session(engine) as session:
        history = session.execute(
            select(Review, Feedback)
            .join(Feedback)
            .where(Review.run_id == run.id)
            .order_by(Review.revision.desc())
        ).all()
    if history:
        last, feedback = history[0]
        answer = Reference.model_validate(last.answer)
        verdict = "Waiting for a second review" if last.disputed else ROUTES[answer.route]
        sync = {"local": "saved locally", "pending": "sync pending", "sent": "synced"}[feedback.state]
        if feedback.state == "pending" and not remote.matches_destination(run.versions):
            sync = "sync paused · reconnect to the original LangSmith workspace"
        st.success(f"Reviewed by {last.reviewer} · {verdict} · {sync}")
        if (
            last.action == "correct"
            and not last.disputed
            and st.button(
                "Add to regression set", icon=":material/playlist_add:", key="promote_" + last.id
            )
        ):
            try:
                label_id = promote(engine, last.id)
                st.success(
                    f"Added case {label_id} to the regression set. To test it, open Run evaluation and choose Reviewed corrections."
                )
            except ValueError as exc:
                st.warning(str(exc))
        with st.expander(f"Review history ({len(history)})"):
            for review, feedback in history:
                st.write(
                    f"{review.created:%d %b %H:%M} UTC · {review.reviewer} · {review.action} · {feedback.state}"
                )
                st.json(review.answer, expanded=False)
                st.caption(
                    f"Helpfulness {value(review.rating)} · {review.preference or 'No comment'}"
                )
        if not st.checkbox("Review this decision again", key="reopen_" + run.id):
            return
    form_id = f"{run.id}_{run.review_revision}"
    token = state.setdefault("submit_" + form_id, uid())
    actions = {
        "approve": "Approve recommendation",
        "correct": "Correct decision",
        "escalate": "Escalate",
    }
    if run.error or not run.result:
        del actions["approve"]
    action = st.segmented_control(
        "Review decision",
        list(actions),
        format_func=actions.get,
        key="action_" + form_id,
        default=None,
        label_visibility="collapsed",
    )
    if not action:
        return
    with st.form("review_" + form_id):
        answer, disputed = _correction(snap, run) if action == "correct" else (None, False)
        if action == "approve" and run.investigation.final != run.investigation.proposal:
            st.warning(
                "You’re approving the agent’s original recommendation. The record will still show why the policy check changed it."
            )
        left, right = st.columns(2)
        alias = state.get("authenticated_reviewer")
        if alias:
            left.caption("Signed-in reviewer")
            left.text(alias)
        else:
            alias = left.text_input("Reviewer alias", value=state.get("alias", ""), max_chars=60)
        rating = right.selectbox(
            "How helpful was the explanation?",
            [None, 0, 1, 2],
            format_func=lambda i: {
                None: "Unrated",
                0: "0 · Didn’t help",
                1: "1 · I had to reopen the documents",
                2: "2 · I knew what to do next",
            }[i],
        )
        preference = st.text_input(
            "What would make the explanation clearer? (optional)", max_chars=300
        )
        if st.form_submit_button("Save review", type="primary"):
            try:
                submit(
                    engine,
                    token=token,
                    run_id=run.id,
                    snapshot_id=run.snapshot_id,
                    revision=run.review_revision,
                    reviewer=alias,
                    action=action,
                    answer=answer,
                    disputed=disputed,
                    rating=rating,
                    preference=preference,
                )
            except ValueError as exc:
                st.error(str(exc))
            else:
                state.alias = alias
                state[seen_key] = run.review_revision + 1
                state.flash = f"Review saved for {snap.invoice.id}."
                st.rerun()


def queue(engine):
    with Session(engine) as session:
        items = session.execute(
            select(Document, Run)
            .select_from(QueueItem)
            .join(Document, Document.id == QueueItem.snapshot_id)
            .join(Run, Run.id == QueueItem.run_id)
            .order_by(Document.case_id)
        ).all()
        disputed = set(
            session.scalars(
                select(Review.run_id)
                .join(Run, Run.id == Review.run_id)
                .join(QueueItem, QueueItem.run_id == Run.id)
                .where(Review.revision == Run.review_revision, Review.disputed)
            )
        )
        pending = [d.id for d, r in items if r.review_revision == 0 or r.id in disputed]
    title(
        "Review queue",
        f"{len(pending)} unresolved  ·  {len(items) - len(pending)} reviewed  ·  ap-demo-v1",
    )
    if not items:
        st.info(
            "There are no invoices yet. Run `python -m invoice_eval.seed_demo` to load the examples."
        )
        return
    left, right = st.columns([1, 3.3], gap="medium")
    with left:
        view = st.selectbox(
            "Queue filter", ["All invoices", "Unresolved", "Reviewed"], label_visibility="collapsed"
        )
        visible = [
            (d, r)
            for d, r in items
            if view == "All invoices" or ((d.id in pending) == (view == "Unresolved"))
        ]
        if not visible:
            st.caption("No invoices in this view.")
            return
        current = state.get("case", next((d.id for d, r in visible if d.case_id == "B"), None))
        if current not in {d.id for d, r in visible}:
            current = visible[0][0].id

        def choose(key):
            state.case = key

        for d, r in visible:
            proposal = r.investigation.proposal if r.result else None
            status = ROUTES[proposal.route] if proposal else human(r.status)
            detail = human(proposal.reason) if proposal else "Open attempt"
            if r.review_revision:
                detail = "Needs a second review" if r.id in disputed else "Reviewed"
            st.button(
                f"**{d.snapshot.invoice.id}**　 {status}  \n{detail} · {age(r)}",
                key="invoice_" + d.case_id,
                type="primary" if d.id == current else "secondary",
                width="stretch",
                on_click=choose,
                args=(d.id,),
            )
    with right:
        doc, run = next((d, r) for d, r in visible if d.id == current)
        snap = doc.snapshot
        inv = snap.invoice
        st.html(
            f'<div class="topline"><span><b class="big">{inv.id}</b>　<span class="muted">Supplier {inv.supplier} · {inv.number}</span></span><span class="big">{money(inv.qty * inv.unit_cents)}</span></div><div class="muted" style="margin-top:6px">{escape(snap.note)}</div>'
        )
        a, b = st.columns(2)
        with a:
            sources(snap)
        with b:
            decision_panel(run, "Agent recommendation")
        if snap.receipt_status != "ok":
            st.warning(
                "The receipt check didn’t finish. Retrying uses the same saved records, so the result won’t change."
            )
        st.subheader("Your decision")
        review_form(engine, snap, run)
        with st.expander("Tool history & retry", expanded=snap.receipt_status != "ok"):
            cols = st.columns([2, 1], vertical_alignment="bottom")
            version = cols[0].selectbox(
                "Version",
                available_versions(),
                index=1,
                format_func=IMPLEMENTATIONS.get,
                key="retry_" + run.id,
            )
            if cols[1].button("Retry lookup", icon=":material/refresh:", width="stretch"):
                try:
                    retry(engine, doc.id, run.id, version, run.review_revision)
                    st.rerun()
                except ValueError as exc:
                    st.warning(str(exc))
            events(run)
            st.json(snap.model_dump(mode="json"), expanded=False)
            with Session(engine) as session:
                previous = session.scalars(
                    select(Run)
                    .where(
                        Run.snapshot_id == doc.id,
                        Run.id != run.id,
                        ~Run.id.in_(select(Attempt.run_id).where(Attempt.run_id.is_not(None))),
                    )
                    .order_by(Run.started.desc())
                ).all()
                for prior in previous:
                    st.caption(f"Previous attempt · {prior.started:%d %b %H:%M} · {prior.status}")
                    st.json(prior.result or {}, expanded=False)
                    for review in session.scalars(select(Review).where(Review.run_id == prior.id)):
                        st.write(review.reviewer, review.action, review.answer)
