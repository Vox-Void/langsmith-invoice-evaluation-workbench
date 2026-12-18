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
            "The app only checks amounts in rand. Ask accounts payable to check the currency."
        )
    if snapshot.order_status != "ok":
        errors["incomplete_lookup"] = "Try opening the purchase order again before you decide."
    elif po is None:
        errors["missing_order"] = "Ask purchasing to find the missing order line."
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
                    "The invoice and order show different quantities. Check with purchasing."
                )
            if inv.currency == po.currency:
                unit_delta = inv.unit_cents - po.unit_cents
                line_delta = unit_delta * inv.qty
            received, receipt_ids, issue = receipt_check(snapshot)
            ids.update(receipt_ids)
            if issue:
                errors[issue] = {
                    "receipt_timeout": "The receipt search timed out. Try again to confirm delivery.",
                    "system_error": "The receipt service didn’t respond. Try again before you decide.",
                    "incomplete_lookup": "Some receipts may be missing. Check all the pages before you decide.",
                    "conflicting_receipt": "Ask the receiving team why the records disagree for "
                    + ", ".join(receipt_ids)
                    + ".",
                }[issue]
            if received is not None:
                outstanding = max(inv.qty - received, 0)
                if received > inv.qty:
                    errors["over_receipt"] = (
                        f"The receipts show {received} units, but the invoice lists {inv.qty}. Ask the receiving team to check the count."
                    )

    if snapshot.history_status != "ok":
        errors["incomplete_lookup"] = (
            "Try checking the supplier’s past invoices again before you decide."
        )
    else:
        prior_ids = sorted({prior.id for prior in matching_priors(snapshot)})
        if prior_ids:
            ids.update(prior_ids)
            holds["duplicate"] = (
                "Check whether the supplier billed us twice. Compare this invoice with "
                + ", ".join(prior_ids)
                + "."
            )
    if unit_delta:
        direction = "above" if unit_delta > 0 else "below"
        holds["price_mismatch"] = (
            f"The invoice price is {_money(unit_delta)} per unit {direction} the order price. "
            f"That’s a difference of {_money(line_delta)} for this line. Check with purchasing."
        )
    if outstanding:
        remaining = (
            "the last unit has" if outstanding == 1 else f"the remaining {outstanding} units have"
        )
        holds["shortage"] = f"Ask the receiving team whether {remaining} arrived."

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
            reason, "The receipts match the full quantity on the invoice. All checks passed."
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
                "Check the rest of the records before you decide."
                if not complete
                else "The agent wants to clear this invoice, but the checks disagree. Review the documents first."
            ),
            "findings": (independent.reason, *independent.findings),
        }
    )
