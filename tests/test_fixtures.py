from collections import Counter

import pytest
from pydantic import ValidationError

from invoice_eval import fixtures


def test_demo_outcomes_and_evidence():
    cases = fixtures.load_cases()
    assert [case.snapshot.case_id for case in cases[:6]] == list("ABCDEF")
    a, b, c, d, e, f = (case.expected for case in cases[:6])
    assert (a.route, a.received, a.outstanding) == ("hold", 80, 20)
    assert b.route == "clear_check" and b.received == 100
    assert b.ids == ("GR-01", "GR-02", "INV-B", "PO-B")
    assert c.route == "hold" and c.received == 80 and "GR-02" not in c.ids
    assert d.route == "manual_review" and d.received is None and d.outstanding is None
    assert e.reason == "duplicate" and "INV-043" in e.ids
    assert (f.reason, f.unit_delta, f.line_delta) == ("price_mismatch", 200, 20000)
    empty = next(case for case in cases if case.snapshot.case_id == "106")
    assert empty.snapshot.receipt_status == "ok"
    assert empty.expected.received == 0


def test_fixture_keys_and_split_integrity():
    cases = fixtures.load_cases()
    assert len({case.snapshot.case_id for case in cases}) == len(cases) == 72
    assert Counter(c.split for c in cases) == {"development": 48, "validation": 12, "holdout": 12}
    families = Counter(c.family for c in cases)
    assert len(families) == 12 and set(families.values()) == {6}
    assert len({(case.family, case.split) for case in cases}) == 12
    for case in cases:
        snapshot, answer = case.snapshot, case.expected
        documents = [snapshot.invoice, snapshot.order, *snapshot.receipts, *snapshot.history]
        assert set(answer.ids) <= {doc.id for doc in documents if doc is not None}
        assert len(answer.ids) == len(set(answer.ids))
        assert answer.invoice_qty == snapshot.invoice.qty


def test_snapshot_loader_needs_no_answer_file(monkeypatch):
    rows = fixtures._rows

    def source_rows(name):
        assert name in {"documents.csv", "receipts.csv", "history.csv"}
        return rows(name)

    monkeypatch.setattr(fixtures, "_rows", source_rows)
    snapshot = fixtures.load_snapshots()[1]
    assert not {"family", "split", "expected"}.intersection(snapshot.model_dump())
    with pytest.raises(ValidationError):
        snapshot.receipts[0].qty = 99


def test_duplicate_label_fails_instead_of_shadowing_an_answer(monkeypatch):
    answers = list(fixtures._rows("answers.csv"))
    monkeypatch.setattr(fixtures, "_rows", lambda _: [*answers, answers[0].copy()])
    with pytest.raises(ValueError, match="Duplicate answer for A"):
        fixtures.load_cases()
