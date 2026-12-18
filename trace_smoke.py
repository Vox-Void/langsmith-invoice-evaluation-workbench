"""Create a single synthetic split-delivery trace with one tool call and correction."""

import os

import langsmith as ls

from invoice_eval.remote import configured_client, run_cli, send_feedback
from receipt_smoke import CASES, decide


@ls.traceable(run_type="tool", name="list_receipts")
def first_receipt(receipts):
    return {"records": receipts[:1]}


@ls.traceable(name="investigate_invoice")
def investigate(inputs):
    selected = first_receipt(inputs["receipts"])
    return decide(inputs["invoice_qty"], selected["records"])


def main():
    client = configured_client()
    run_id, feedback_id = str(ls.uuid7()), str(ls.uuid7())
    print("Root run", run_id, "feedback", feedback_id)
    with ls.tracing_context(
        enabled=True, client=client, project_name=os.environ["LANGSMITH_PROJECT"]
    ):
        result = investigate(
            CASES[1]["inputs"],
            langsmith_extra={"run_id": run_id, "metadata": {"case_id": "B"}},
        )
    client.flush()
    send_feedback(
        feedback_id,
        run_id,
        {
            "key": "reviewer_agrees",
            "score": 0,
            "comment": "Synthetic review. GR-02 supplies the remaining 20 units. Clear the check.",
        },
        client=client,
    )
    print("Feedback confirmed. Original proposal", result)


if __name__ == "__main__":
    run_cli(main)
