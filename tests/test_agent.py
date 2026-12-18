import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from invoice_eval.agent import MAX_LOOKUPS, investigate
from invoice_eval.fixtures import load_cases, load_snapshots
from invoice_eval.tools import PAGE_SIZE, TOOLS, lookup, lookups_complete

A, B, C, D, E, F = load_snapshots()[:6]


def test_candidate_and_rules_against_separate_non_holdout_key():
    for case in load_cases():
        if case.split == "holdout":
            continue
        for version in ("candidate", "rules"):
            result = investigate(case.snapshot, version)
            assert result.error is None
            assert result.final == result.proposal
            expected = case.expected.model_dump()
            assert result.proposal.model_dump(include=set(expected)) == expected, (
                case.snapshot.case_id
            )


def test_partial_page_preserves_wrong_proposal_and_forces_review():
    run = investigate(B, "baseline")
    assert run.proposal.route == "hold" and run.proposal.received == 80
    assert run.independent.route == "clear_check" and run.independent.received == 100
    assert run.final.route == "manual_review" and not run.complete
    receipt_page = next(e.result for e in run.events if e.name == "list_receipts")
    assert [row["id"] for row in receipt_page["records"]] == ["GR-01"]
    assert receipt_page["next_page"] == 2 and not receipt_page["complete"]


def test_successful_empty_history_keeps_query_and_no_hits():
    history = investigate(B, "candidate").events[-1]
    assert history.name == "find_prior_invoices"
    assert history.result["records"] == [] and history.result["complete"]
    assert history.result["query"]["exclude_id"] == B.invoice.id


def test_candidate_follows_every_page_and_gate_rejects_skipping_one():
    first, second = B.receipts
    case = B.model_copy(update={"receipts": (first,) * PAGE_SIZE + (second,)})
    run = investigate(case, "candidate")
    assert run.complete and run.proposal.route == "clear_check"
    assert len(run.events) == 5 and run.events[-1].arguments == {"page": 2}
    skipped = [e for e in run.events if e.name != "list_receipts" or e.arguments["page"] != 1]
    assert not lookups_complete(skipped)


@pytest.mark.parametrize(
    "name,arguments",
    [
        ("list_receipts", {"page": 0}),
        ("list_receipts", {"page": "1"}),
        ("list_receipts", {"page": 1, "page_size": 2}),
        ("get_invoice", {"case_id": "A"}),
        ("get_answer", {}),
    ],
)
def test_requests_are_strict_and_case_scoped(name, arguments):
    with pytest.raises(ValueError):
        lookup(B, name, arguments)


class ScriptedClient:
    """Responses API double. No client construction, key or network access."""

    def __init__(self, *steps):
        self.steps = iter(steps)
        self.requests = []
        self.responses = self

    def create(self, **request):
        self.requests.append(deepcopy(request))
        step = next(self.steps)
        if isinstance(step, Exception):
            raise step
        name, arguments = step
        call = SimpleNamespace(
            type="function_call",
            name=name,
            call_id=str(len(self.requests)),
            arguments=json.dumps(arguments),
        )
        return SimpleNamespace(
            status="completed", output=[call], usage=SimpleNamespace(total_tokens=8)
        )


READ = [
    ("get_invoice", {}),
    ("list_receipts", {"page": 1}),
    ("get_purchase_order", {}),
    ("find_prior_invoices", {"page": 1}),
]
CLEAR = {
    "route": "clear_check",
    "reason": "matched",
    "ids": ["INV-B", "PO-B", "GR-01", "GR-02"],
    "invoice_qty": 100,
    "received": 100,
    "outstanding": 0,
    "unit_delta": 0,
    "line_delta": 0,
    "findings": [],
    "explanation": "Clear this check. Both delivery notes account for all 100 units.",
}


def test_scripted_live_model_retrieves_docs_and_retries_once_without_leaking_labels():
    client = ScriptedClient(*READ, ("submit_decision", {}), ("submit_decision", CLEAR))
    run = investigate(B, "live", client=client)
    assert run.final.route == "clear_check" and run.complete and not run.error
    assert run.model_calls == 6 and run.tokens == 48
    assert [event.name for event in run.events] == [name for name, _ in READ]
    first = client.requests[0]
    assert set(json.loads(first["input"][0]["content"])) == {"note", "case_id", "as_of", "revision"}
    assert {tool["name"] for tool in first["tools"]} == set(TOOLS) | {"submit_decision"}
    for event in run.events:
        assert {"expected", "split", "family", "correction"}.isdisjoint(event.result)
    assert json.loads(client.requests[1]["input"][-1]["output"]) == run.events[0].result


@pytest.mark.parametrize(
    "snapshot,steps,proposal",
    [
        (A, READ, CLEAR),  # actual shortage
        (B, READ[:-1], CLEAR),  # skipped required duplicate check
        (B, READ, {**CLEAR, "ids": [*CLEAR["ids"], "ghost"]}),
        (B, READ, {**CLEAR, "received": 101}),
        (B, READ, {**CLEAR, "findings": ["duplicate"]}),
        (D, READ, CLEAR),  # timeout
    ],
)
def test_clearance_requires_retrieval_and_matching_evidence(snapshot, steps, proposal):
    client = ScriptedClient(*steps, ("submit_decision", proposal))
    result = investigate(snapshot, "live", client=client)
    assert result.proposal.route == "clear_check"
    assert result.final.route == "manual_review"


@pytest.mark.parametrize(
    "steps,reason",
    [
        ([("get_invoice", {})] * (MAX_LOOKUPS + 1), "budget_exhausted"),
        ([("submit_decision", {"route": "pay"})] * 2, "invalid_output"),
        ([TimeoutError("private error text")], "model_timeout"),
    ],
)
def test_failures_are_bounded_and_inspectable(steps, reason):
    result = investigate(B, "live", client=ScriptedClient(*steps))
    assert result.error == reason
    assert result.final.route == "manual_review" and result.model_calls == len(steps)
    assert len(result.events) <= MAX_LOOKUPS
    assert "private error text" not in result.model_dump_json()


def test_missing_configuration_never_calls_provider(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = investigate(B, "live")
    assert result.error == "not_configured" and result.model_calls == 0
    assert result.final.route == "manual_review"
