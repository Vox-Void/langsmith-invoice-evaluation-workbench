"""One investigation entry point for the queue, local comparisons and remote traces."""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic

from pydantic import Field

from .domain import Decision, Investigation, Snapshot, ToolEvent
from .policy import assess, gate
from .tools import TOOLS, lookup, lookups_complete

PROMPT_VERSION = "investigate-v1"
MAX_LOOKUPS = 8
MAX_MODEL_CALLS = MAX_LOOKUPS + 2  # submission plus one schema retry
MAX_OUTPUT_TOKENS = 750


def model_id(version: str) -> str:
    if version == "live":
        return os.getenv("OPENAI_MODEL", "")
    return "rules" if version == "rules" else "scripted"


FAILURES = {
    "not_configured": "Set the model name and API key before trying again.",
    "budget_exhausted": "The agent reached its limit. Check the remaining records yourself.",
    "invalid_output": "The model tried twice but still couldn’t give a valid decision.",
    "model_timeout": "The model took too long to respond. Try again or check the documents yourself.",
    "model_error": "The model request failed. Check your connection and try again.",
}


class InvestigationFailure(Exception):
    pass


class _Submission(Decision):
    """Require the model to supply every field, even when the value is unknown."""

    invoice_qty: int = Field(gt=0)
    received: int | None = Field(ge=0)
    outstanding: int | None = Field(ge=0)
    unit_delta: int | None
    line_delta: int | None
    findings: tuple[str, ...]
    reason: str = Field(min_length=1)
    explanation: str = Field(min_length=1)


@dataclass
class _Run:
    snapshot: Snapshot
    events: list[ToolEvent] = field(default_factory=list)
    model_calls: int = 0
    tokens: int | None = None

    def read(self, name: str, arguments: dict, *, first_only: bool = False) -> dict:
        if len(self.events) >= MAX_LOOKUPS:
            raise InvestigationFailure("budget_exhausted")
        event = lookup(self.snapshot, name, arguments, first_only=first_only)
        self.events.append(event)
        return event.result


def _scripted(run: _Run, first_only: bool) -> Decision:
    """Both scripts apply the same rules to only what their tools returned."""
    invoice = run.read("get_invoice", {})
    order = run.read("get_purchase_order", {})
    receipts = run.read("list_receipts", {"page": 1}, first_only=first_only)
    history = run.read("find_prior_invoices", {"page": 1})

    def collect(name: str, result: dict, stop: bool = False) -> list:
        rows = list(result["records"])
        while result["next_page"] and not stop:
            result = run.read(name, {"page": result["next_page"]})
            rows.extend(result["records"])
        return rows

    # The baseline deliberately treats its first receipt page as exhaustive.
    observed = Snapshot(
        case_id=run.snapshot.case_id,
        revision=run.snapshot.revision,
        note=run.snapshot.note,
        as_of=run.snapshot.as_of,
        invoice=invoice["records"][0],
        order=order["records"][0] if order["records"] else None,
        ambiguous_order=order["ambiguous_order"],
        order_status=order["status"],
        receipts=collect("list_receipts", receipts, first_only),
        receipt_status=receipts["status"],
        history=collect("find_prior_invoices", history),
        history_status=history["status"],
    )
    return assess(observed)


def _schemas() -> list[dict]:
    functions = []
    for name, (function, request) in TOOLS.items():
        schema = request.model_json_schema()
        schema.setdefault("required", [])
        functions.append(
            {
                "type": "function",
                "name": name,
                "description": function.__doc__,
                "parameters": schema,
                "strict": True,
            }
        )
    functions.append(
        {
            "type": "function",
            "name": "submit_decision",
            "strict": True,
            "description": "Submit a single complete recommendation.",
            "parameters": _Submission.model_json_schema(),
        }
    )
    return functions


def _tool_loop(run: _Run, client) -> Decision:
    instructions = Path(__file__).with_name(PROMPT_VERSION + ".txt").read_text(encoding="utf-8")
    summary = run.snapshot.model_dump_json(include={"case_id", "note", "as_of", "revision"})
    messages = [{"role": "user", "content": summary}]
    schemas = _schemas()
    deadline = monotonic() + 90
    retried = False
    while run.model_calls < MAX_MODEL_CALLS:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise InvestigationFailure("model_timeout")
        run.model_calls += 1
        response = client.responses.create(
            model=model_id("live"),
            instructions=instructions,
            input=messages,
            tools=schemas,
            tool_choice="required",
            parallel_tool_calls=False,
            store=False,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            timeout=min(remaining, 20),
        )
        if response.usage is not None:
            run.tokens = (run.tokens or 0) + response.usage.total_tokens
        calls = [item for item in response.output if item.type == "function_call"]
        if response.status != "completed" or len(calls) != 1:
            if retried:
                raise InvestigationFailure("invalid_output")
            retried = True
            messages.append({"role": "user", "content": "Return exactly one valid function call."})
            continue

        messages.extend(response.output)
        call = calls[0]
        try:
            if call.name == "submit_decision":
                return _Submission.model_validate_json(call.arguments, strict=True)
            result = run.read(call.name, json.loads(call.arguments))
        except ValueError:
            if retried:
                raise InvestigationFailure("invalid_output") from None
            retried = True
            result = {"error": "Invalid request. Retry once using the declared schema."}
        messages.append(
            {
                "type": "function_call_output",
                "call_id": call.call_id,
                "output": json.dumps(result),
            }
        )
    raise InvestigationFailure("budget_exhausted")


def _live(run: _Run, client) -> Decision:
    from openai import APIError, APITimeoutError, OpenAI

    try:
        if client is not None:
            return _tool_loop(run, client)
        if not model_id("live") or not os.getenv("OPENAI_API_KEY"):
            raise InvestigationFailure("not_configured")
        with OpenAI(max_retries=0) as provider:
            return _tool_loop(run, provider)
    except (APITimeoutError, TimeoutError):
        raise InvestigationFailure("model_timeout") from None
    except APIError:
        raise InvestigationFailure("model_error") from None


def investigate(snapshot: Snapshot, version: str, *, client=None) -> Investigation:
    """Keep the recommendation intact when independent checks prevent clearance."""
    run = _Run(snapshot)
    independent = assess(snapshot)
    error = None
    try:
        if version == "rules":
            proposal = independent
        elif version in ("baseline", "candidate"):
            proposal = _scripted(run, first_only=version == "baseline")
        elif version == "live":
            proposal = _live(run, client)
        else:
            raise ValueError(f"Unknown investigator version {version!r}")
    except InvestigationFailure as exc:
        error = str(exc)
        proposal = Decision(
            route="manual_review",
            reason=error,
            explanation=FAILURES[error],
            invoice_qty=snapshot.invoice.qty,
            ids=(),
            received=None,
            outstanding=None,
        )
    if version == "rules":
        complete = all(
            x == "ok"
            for x in (snapshot.order_status, snapshot.receipt_status, snapshot.history_status)
        )
    else:
        complete = lookups_complete(run.events)
    return Investigation(
        proposal=proposal,
        independent=independent,
        final=gate(proposal, independent, complete),
        complete=complete,
        events=tuple(run.events),
        model_calls=run.model_calls,
        tokens=run.tokens,
        error=error,
    )
