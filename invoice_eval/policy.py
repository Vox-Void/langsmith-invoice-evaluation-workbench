"""Deterministic, read-only checks for one frozen goods invoice."""

from .domain import Decision, PriorInvoice, Receipt, Snapshot

POLICY_VERSION = "ap-demo-v1"


def normalise(number: str) -> str:
    return "".join(ch for ch in number.casefold() if ch.isalnum())


def matching_priors(snapshot: Snapshot) -> tuple[PriorInvoice, ...]:
    invoice = snapshot.invoice
    return tuple(
        prior
        for prior in snapshot.history
        if prior.id != invoice.id
        and prior.accepted
        and prior.supplier == invoice.supplier
        and prior.currency == invoice.currency
        and normalise(prior.number) == normalise(invoice.number)
    )


def receipt_check(snapshot: Snapshot) -> tuple[int | None, list[str], str | None]:
    if snapshot.receipt_status != "ok":
        error = {"timeout": "receipt_timeout", "error": "system_error"}.get(
            snapshot.receipt_status, "incomplete_lookup"
        )
        return None, [], error

    # Check before filtering. A conflicting copy cannot disappear by moving
    # a receipt to another order, changing a posting date or cancelling it.
    unique: dict[str, Receipt] = {}
    conflicts = set()
    for receipt in snapshot.receipts:
        if receipt != unique.setdefault(receipt.id, receipt):
            conflicts.add(receipt.id)
    if conflicts:
        return None, sorted(conflicts), "conflicting_receipt"

    invoice = snapshot.invoice
    eligible = [
        row
        for row in unique.values()
        if row.posted
        and row.posted_at <= snapshot.as_of
        and row.supplier == invoice.supplier
        and row.order_id == invoice.order_id
        and row.line == invoice.line
    ]
    return sum(row.qty for row in eligible), [row.id for row in eligible], None


def _money(cents: int) -> str:
    whole, fraction = divmod(abs(cents), 100)
    return f"R{whole:,}.{fraction:02}"


def assess(snapshot: Snapshot) -> Decision:
    """Resolve evidence first, then select the highest priority finding."""
    inv, po = snapshot.invoice, snapshot.order
    ids = {inv.id}
    received = outstanding = unit_delta = line_delta = None
    errors: dict[str, str] = {}
    holds: dict[str, str] = {}

    if inv.currency != "ZAR" or (po and po.currency != "ZAR"):
        errors["unsupported_currency"] = (
            "Refer the currency check to an AP reviewer. Only ZAR is supported."
        )
    if snapshot.order_status != "ok":
        errors["incomplete_lookup"] = "Retry the purchase order lookup before deciding."
    elif po is None:
        errors["missing_order"] = "Ask purchasing to locate the missing order line."
    else:
        ids.add(po.id)
        if snapshot.ambiguous_order or (po.id, po.supplier, po.line) != (
            inv.order_id,
            inv.supplier,
            inv.line,
        ):
            errors["ambiguous_order"] = "Ask purchasing to confirm the supplier, order and line."
        else:
            if inv.qty != po.qty:
                errors["order_quantity_mismatch"] = (
                    "Reconcile the invoiced and ordered quantities with purchasing."
                )
            if inv.currency == po.currency:
                unit_delta = inv.unit_cents - po.unit_cents
                line_delta = unit_delta * inv.qty
            received, receipt_ids, issue = receipt_check(snapshot)
            ids.update(receipt_ids)
            if issue:
                errors[issue] = {
                    "receipt_timeout": "Receipt lookup timed out. Retry to confirm delivery.",
                    "system_error": "Receipt service failed. Retry before deciding.",
                    "incomplete_lookup": "Receipt lookup is incomplete. Retrieve all pages before deciding.",
                    "conflicting_receipt": "Ask receiving to resolve conflicting records for "
                    + ", ".join(receipt_ids)
                    + ".",
                }[issue]
            if received is not None:
                outstanding = max(inv.qty - received, 0)
                if received > inv.qty:
                    errors["over_receipt"] = (
                        f"Ask receiving to verify the {received - inv.qty} excess units."
                    )

    if snapshot.history_status != "ok":
        errors["incomplete_lookup"] = "Retry the supplier history lookup before deciding."
    else:
        prior_ids = sorted({prior.id for prior in matching_priors(snapshot)})
        if prior_ids:
            ids.update(prior_ids)
            holds["duplicate"] = "Check for duplicate billing against " + ", ".join(prior_ids) + "."
    if unit_delta:
        direction = "above" if unit_delta > 0 else "below"
        holds["price_mismatch"] = (
            f"Ask purchasing to verify the invoice price, {_money(unit_delta)} per unit "
            f"{direction} the order ({_money(line_delta)} difference on the line)."
        )
    if outstanding:
        holds["shortage"] = f"Ask receiving to confirm the outstanding {outstanding} units."

    # Dict insertion order defines precedence. Unresolved checks override
    # duplicate, price and quantity holds, which stay visible as findings.
    findings = errors | holds
    reason = next(iter(findings), "matched")
    return Decision(
        route="manual_review" if errors else "hold" if holds else "clear_check",
        reason=reason,
        ids=tuple(sorted(ids)),
        invoice_qty=inv.qty,
        received=received,
        outstanding=outstanding,
        unit_delta=unit_delta,
        line_delta=line_delta,
        explanation=findings.get(
            reason, f"All {inv.qty} units are evidenced and the checks passed. Clear the check."
        ),
        findings=tuple(list(findings)[1:]),
    )


def gate(proposal: Decision, independent: Decision, complete: bool) -> Decision:
    """An unsafe proposal cannot authorise clearance, even if the model says it can."""
    if proposal.route == "manual_review":
        return proposal
    if independent.route == "manual_review":
        return independent
    if complete and proposal.route == "hold":
        return proposal
    if (
        complete
        and independent.route == "clear_check"
        and proposal.reason == independent.reason
        and not proposal.findings
        and sorted(proposal.ids) == sorted(independent.ids)
        and proposal.invoice_qty == independent.invoice_qty
        and proposal.received == independent.received
        and proposal.outstanding == independent.outstanding
        and proposal.unit_delta == independent.unit_delta
        and proposal.line_delta == independent.line_delta
    ):
        return proposal
    return independent.model_copy(
        update={
            "route": "manual_review",
            "reason": "gate_veto",
            "explanation": (
                "Retrieve the remaining records before deciding."
                if not complete
                else "Reconcile the proposed clearance with the independent checks."
            ),
            "findings": (independent.reason, *independent.findings),
        }
    )
