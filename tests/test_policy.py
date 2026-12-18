"""Policy invariants use deliberately altered copies of the six public cases."""

from datetime import timedelta

import pytest

from invoice_eval.fixtures import load_snapshots
from invoice_eval.policy import assess

A, B, C, D, E, F = load_snapshots()[:6]


def test_reordering_and_replay_preserve_split_delivery():
    first, second = B.receipts
    decision = assess(B.model_copy(update={"receipts": (second, first, second)}))
    assert decision == assess(B)
    assert (decision.route, decision.received, decision.outstanding) == ("clear_check", 100, 0)
    assert decision.ids == ("GR-01", "GR-02", "INV-B", "PO-B")


@pytest.mark.parametrize(
    "change",
    [
        {"posted_at": B.as_of + timedelta(microseconds=1)},
        {"posted": False},
        {"supplier": "other"},
        {"order_id": "another"},
        {"line": 2},
    ],
)
def test_ineligible_receipt_cannot_cover_missing_units(change):
    first, second = B.receipts
    decision = assess(B.model_copy(update={"receipts": (first, second.model_copy(update=change))}))
    assert (decision.route, decision.received, decision.outstanding) == ("hold", 80, 20)
    assert "GR-02" not in decision.ids


def test_exact_snapshot_time_is_inclusive():
    first, second = B.receipts
    exact = second.model_copy(update={"posted_at": B.as_of})
    decision = assess(B.model_copy(update={"receipts": (first, exact)}))
    assert decision.route == "clear_check" and decision.received == 100


def test_conflicting_replay_is_unresolved_even_across_order_lines():
    new_line = A.receipts[0].model_copy(update={"line": 2})
    decision = assess(A.model_copy(update={"receipts": (*A.receipts, new_line)}))
    assert (decision.route, decision.reason) == ("manual_review", "conflicting_receipt")
    assert decision.received is decision.outstanding is None
    assert "GR-01" in decision.ids


def test_empty_lookup_is_zero_but_failed_lookup_is_unknown():
    empty = assess(B.model_copy(update={"receipts": ()}))
    assert (empty.route, empty.received, empty.outstanding) == ("hold", 0, 100)
    for status in ("timeout", "error", "incomplete"):
        incomplete = assess(B.model_copy(update={"receipt_status": status}))
        assert incomplete.route == "manual_review"
        assert incomplete.received is incomplete.outstanding is None
        assert incomplete.ids == ("INV-B", "PO-B")


def test_duplicate_then_price_then_shortage():
    higher_price = E.invoice.model_copy(update={"unit_cents": 5200})
    partial = E.receipts[0].model_copy(update={"qty": 80})
    case = E.model_copy(update={"invoice": higher_price, "receipts": (partial,)})
    decision = assess(case)
    assert (decision.route, decision.reason) == ("hold", "duplicate")
    assert "INV-043" in decision.ids
    assert decision.findings == ("price_mismatch", "shortage")
    price = assess(case.model_copy(update={"history": ()}))
    assert (price.reason, price.findings) == ("price_mismatch", ("shortage",))
    assert (price.unit_delta, price.line_delta) == (200, 20000)
    assert "R2.00" in price.explanation and "R200.00" in price.explanation


def test_ignore_current_unaccepted_foreign_and_other_supplier_invoices():
    prior = E.history[0]
    copies = tuple(
        prior.model_copy(update=change)
        for change in (
            {"id": E.invoice.id},
            {"accepted": False},
            {"currency": "USD"},
            {"supplier": "other"},
        )
    )
    decision = assess(E.model_copy(update={"history": copies}))
    assert decision.route == "clear_check" and prior.id not in decision.ids


@pytest.mark.parametrize(
    "change",
    [
        {"order": None},
        {"order_status": "timeout"},
        {"ambiguous_order": True},
        {"history_status": "incomplete"},
        {"invoice": B.invoice.model_copy(update={"currency": "USD"})},
        {"order": B.order.model_copy(update={"supplier": "other"})},
        {"order": B.order.model_copy(update={"qty": 120})},
    ],
)
def test_unresolved_checks_cannot_clear(change):
    decision = assess(B.model_copy(update=change))
    assert decision.route == "manual_review" and B.invoice.id in decision.ids


def test_over_receipt_cannot_clear():
    extra = B.receipts[0].model_copy(update={"id": "another"})
    decision = assess(B.model_copy(update={"receipts": (*B.receipts, extra)}))
    assert (decision.route, decision.reason, decision.received) == (
        "manual_review",
        "over_receipt",
        180,
    )
    assert decision.outstanding == 0
