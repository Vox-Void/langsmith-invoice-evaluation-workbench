# Synthetic invoice cases v1

The four [data files](../invoice_eval/data/) ship with the Python package. All 72 cases use fictional records, supplier codes and operator notes. A through F follow the supplied build guide. The remaining 66 cases were authored for this demo. No account, payment, business or personal data was imported.

## Reading a case

1. Find its row in [documents.csv](../invoice_eval/data/documents.csv). Each line is one invoice and its linked order at noon in South Africa on 21 May 2026. The order uses the invoiced quantity, supplier and line. An empty order price means the order could not be found. Orders are in ZAR. Prices and differences are integer cents.
2. Look up the same case ID in [receipts.csv](../invoice_eval/data/receipts.csv) and [history.csv](../invoice_eval/data/history.csv). IDs are scoped to a case. Rows preserve duplicate events, rejected copies, other suppliers and late postings. A successful lookup with no rows differs from a failed or partial lookup.
3. Record a label before inspecting [answers.csv](../invoice_eval/data/answers.csv). Blank numeric fields mean unknown. Price differences are signed, with order price subtracted from invoice price. Outstanding quantity bottoms out at zero. References list the invoice, available order and all supporting receipt and prior invoice IDs. An unresolved conflict cites the contested receipt. A failed receipt lookup cannot establish a quantity.

The agent should receive only a case identifier, snapshot identifier, operator note and read-only tools for that snapshot. The evaluator joins answers by case ID. Keep the answer file, family names, split names and reviewer changes outside the agent context.

## How to use the split

| Split | Cases | Families |
| --- | ---: | --- |
| Development | 48 | Single receipts, split receipts, shortages, unrelated receipts, duplicate invoices, price discrepancies, missing or ambiguous orders, incomplete lookups |
| Validation | 12 | Repeated receipt events and late arrivals |
| Holdout | 12 | Similar supplier references and conflicting evidence |

Each family has six examples. Keep whole families together. Use development for changes and validation to choose a proposed automation rule. Reserve holdout for a final check after recording the acceptance criteria. Anyone who can read the source files can read these labels. If a result informs tuning, retire that holdout and write new unseen cases.

## Label provenance and reuse

Codex wrote these reference rows separately from the agent and policy implementation, using the guide's fictional policy. No second reviewer has independently labelled or adjudicated them. Before a pilot, ask a reviewer to label a sample from the three source files, log disagreements with their consent and publish any changes as a new revision. Preserve this revision for existing experiments.

These original fixtures are included for use with the demo. No external datasets were used and no separate public redistribution licence has been assigned.
