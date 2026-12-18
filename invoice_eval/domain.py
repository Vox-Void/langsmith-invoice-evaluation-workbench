"""Shared contracts. A snapshot contains no answer key or split information."""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Route = Literal["clear_check", "hold", "manual_review"]
LookupStatus = Literal["ok", "timeout", "error", "incomplete"]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Invoice(Frozen):
    id: str
    supplier: str
    number: str
    currency: str = "ZAR"
    order_id: str
    line: int
    qty: int = Field(gt=0, strict=True)
    unit_cents: int = Field(ge=0, strict=True)


class Order(Frozen):
    id: str
    supplier: str
    line: int
    qty: int = Field(gt=0, strict=True)
    unit_cents: int = Field(ge=0, strict=True)
    currency: str = "ZAR"


class Receipt(Frozen):
    id: str
    supplier: str
    order_id: str
    line: int
    qty: int = Field(gt=0, strict=True)
    posted_at: AwareDatetime
    posted: bool = True


class PriorInvoice(Frozen):
    id: str
    supplier: str
    number: str
    currency: str = "ZAR"
    accepted: bool = True


class Snapshot(Frozen):
    case_id: str
    revision: int = 1
    note: str
    as_of: AwareDatetime
    invoice: Invoice
    order: Order | None = None
    ambiguous_order: bool = False
    receipts: tuple[Receipt, ...] = ()
    history: tuple[PriorInvoice, ...] = ()
    receipt_status: LookupStatus = "ok"
    history_status: LookupStatus = "ok"
    order_status: LookupStatus = "ok"


class Reference(Frozen):
    route: Route
    reason: str
    ids: tuple[str, ...]
    invoice_qty: int
    received: int | None
    outstanding: int | None
    unit_delta: int | None = None
    line_delta: int | None = None


class Case(Frozen):
    snapshot: Snapshot
    expected: Reference
    family: str
    split: Literal["development", "validation", "holdout"]


class Decision(Reference):
    explanation: str
    findings: tuple[str, ...] = ()


class ToolEvent(Frozen):
    name: str
    arguments: dict
    result: dict


class Investigation(Frozen):
    proposal: Decision
    final: Decision
    independent: Decision
    events: tuple[ToolEvent, ...] = ()
    complete: bool
    model_calls: int = 0
    tokens: int | None = None
    error: str | None = None
