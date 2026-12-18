"""Read the synthetic v1 snapshots separately from their evaluator-only labels."""

from collections import defaultdict
from csv import DictReader
from datetime import datetime
from pathlib import Path

from .domain import Case, Invoice, Order, PriorInvoice, Receipt, Reference, Snapshot

DATA = Path(__file__).with_name("data")
AS_OF = datetime.fromisoformat("2026-05-21T12:00:00+02:00")


def _rows(name: str):
    with (DATA / name).open(encoding="utf-8", newline="") as source:
        yield from DictReader(source)


def load_snapshots() -> list[Snapshot]:
    """Construct source records without opening the answer key."""
    receipts = defaultdict(list)
    for row in _rows("receipts.csv"):
        case_id = row.pop("case_id")
        receipts[case_id].append(Receipt(qty=int(row.pop("qty")), **row))

    history = defaultdict(list)
    for row in _rows("history.csv"):
        case_id = row.pop("case_id")
        history[case_id].append(PriorInvoice(**row))

    snapshots = {}
    for row in _rows("documents.csv"):
        case_id = row.pop("case_id")
        if case_id in snapshots:
            raise ValueError(f"Duplicate document row for {case_id}")
        note = row.pop("note")
        order_cents = row.pop("order_cents")
        ambiguous_order = row.pop("ambiguous_order")
        receipt_status = row.pop("receipt_status")
        invoice = Invoice(
            id=row.pop("invoice_id"),
            qty=int(row.pop("qty")),
            unit_cents=int(row.pop("unit_cents")),
            **row,
        )
        # In v1 the PO shares the billed quantity, supplier and line, always in ZAR.
        order = None
        if order_cents:
            order = Order(
                id=invoice.order_id,
                supplier=invoice.supplier,
                line=invoice.line,
                qty=invoice.qty,
                unit_cents=int(order_cents),
            )
        snapshots[case_id] = Snapshot(
            case_id=case_id,
            as_of=AS_OF,
            note=note,
            invoice=invoice,
            order=order,
            ambiguous_order=ambiguous_order,
            receipt_status=receipt_status,
            receipts=tuple(receipts.pop(case_id, [])),
            history=tuple(history.pop(case_id, [])),
        )
    if receipts or history:
        raise ValueError("Receipt or supplier history refers to an unknown snapshot")
    return list(snapshots.values())


def load_cases() -> list[Case]:
    """Join by ID, preserving source order, with A to F first for the demo."""
    labels = {}
    for row in _rows("answers.csv"):
        case_id = row.pop("case_id")
        if case_id in labels:
            raise ValueError(f"Duplicate answer for {case_id}")
        labels[case_id] = row

    cases = []
    for snapshot in load_snapshots():
        row = labels.pop(snapshot.case_id, None)
        if row is None:
            raise ValueError(f"Missing answer for {snapshot.case_id}")
        family = row.pop("family")
        split = row.pop("split")
        ids = tuple(row.pop("ids").split())
        values = {key: value or None for key, value in row.items()}
        cases.append(
            Case(
                snapshot=snapshot,
                expected=Reference(ids=ids, **values),
                family=family,
                split=split,
            )
        )
    if labels:
        raise ValueError("An answer refers to an unknown snapshot")
    return cases
