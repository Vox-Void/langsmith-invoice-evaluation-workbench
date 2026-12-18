"""Read-only, case-scoped evidence tools shared by scripted and live runs."""

from collections.abc import Sequence
from typing import Any

from langsmith import traceable
from langsmith.run_helpers import get_current_run_tree
from pydantic import BaseModel, ConfigDict, Field

from .domain import Snapshot, ToolEvent
from .policy import matching_priors, normalise

TOOL_VERSION = "snapshot-v1"
PAGE_SIZE = 10


class NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Page(NoArguments):
    page: int = Field(ge=1, description="First page is 1. Follow next_page until null.")


def _result(
    records: Sequence[BaseModel],
    status: str,
    query: dict,
    page: int = 1,
    page_size: int = PAGE_SIZE,
) -> dict[str, Any]:
    if status in ("timeout", "error"):
        records = ()
    offset = (page - 1) * page_size
    if offset >= len(records) and page != 1:
        raise ValueError("Requested page is outside this lookup")
    end = offset + page_size
    return {
        "query": query,
        "status": status,
        "records": [row.model_dump(mode="json") for row in records[offset:end]],
        "complete": status == "ok" and end >= len(records),
        "next_page": page + 1 if end < len(records) else None,
    }


def get_invoice(snapshot: Snapshot) -> dict:
    """Read this case's invoice, including the supplier, order link and amount in cents."""
    return _result([snapshot.invoice], "ok", {"case_id": snapshot.case_id})


def get_purchase_order(snapshot: Snapshot) -> dict:
    """Read the linked order line. Check for a missing or ambiguous match."""
    inv = snapshot.invoice
    records = [snapshot.order] if snapshot.order else []
    result = _result(records, snapshot.order_status, {"order_id": inv.order_id, "line": inv.line})
    result["ambiguous_order"] = snapshot.ambiguous_order
    return result


def list_receipts(snapshot: Snapshot, page: int = 1, page_size: int = PAGE_SIZE) -> dict:
    """Read raw receipt events. Check postings, dates, links and repeated IDs across pages."""
    return _result(
        snapshot.receipts,
        snapshot.receipt_status,
        {"as_of": snapshot.as_of.isoformat()},
        page,
        page_size,
    )


def find_prior_invoices(snapshot: Snapshot, page: int = 1) -> dict:
    """Find accepted invoices with matching supplier, normalised number and currency, excluding this one."""
    inv = snapshot.invoice
    query = {
        "supplier": inv.supplier,
        "number": normalise(inv.number),
        "currency": inv.currency,
        "exclude_id": inv.id,
    }
    return _result(matching_priors(snapshot), snapshot.history_status, query, page)


TOOLS = {
    "get_invoice": (get_invoice, NoArguments),
    "get_purchase_order": (get_purchase_order, NoArguments),
    "list_receipts": (list_receipts, Page),
    "find_prior_invoices": (find_prior_invoices, Page),
}


def lookup(snapshot: Snapshot, name: str, arguments: dict, *, first_only: bool = False) -> ToolEvent:
    """Validate a request before dispatch. The model cannot choose a case or change the page size."""
    if name not in TOOLS:
        raise ValueError("Unknown tool")
    function, schema = TOOLS[name]
    kwargs = schema.model_validate(arguments).model_dump()
    if name == "list_receipts" and first_only:
        kwargs["page_size"] = 1
    if get_current_run_tree() is not None:
        # Do not expose records omitted from a page in its own trace inputs.
        function = traceable(
            run_type="tool",
            name=name,
            process_inputs=lambda inputs: {"case_id": snapshot.case_id, **kwargs},
        )(function)
    return ToolEvent(name=name, arguments=kwargs, result=function(snapshot, **kwargs))


def lookups_complete(events: Sequence[ToolEvent]) -> bool:
    """A last page by itself is insufficient. Prove a chain from page 1 for every check."""
    for name in TOOLS:
        pages = {e.arguments.get("page", 1): e.result for e in events if e.name == name}
        page = 1
        while page in pages:
            record = pages[page]
            if record["complete"]:
                break
            if record["status"] != "ok" or record["next_page"] != page + 1:
                return False
            page += 1
        else:
            return False
    return True
