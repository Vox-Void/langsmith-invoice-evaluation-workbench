# The 72 demo invoices

All 72 invoices, supplier codes and notes are fictional. Cases A to F follow the original build guide. The other 66 were written for this demo. The [four CSV files](../invoice_eval/data/) come with the Python package and contain no real account, payment, business or personal data.

## Check an invoice by hand

1. Find case B in [documents.csv](../invoice_eval/data/documents.csv). Each row shows the invoice and order details as they stood at noon in South Africa on 21 May 2026. In this version, the order and invoice share the same quantity, supplier and line. A blank order price means the order couldn't be found. Orders are in rand and prices are in whole cents.
2. Filter [receipts.csv](../invoice_eval/data/receipts.csv) and [history.csv](../invoice_eval/data/history.csv) by the same case ID. Document IDs can repeat across cases. For B, GR-01 covers 80 units and GR-02 covers the other 20. Other cases include repeated receipts, rejected invoices, different suppliers and late postings.
3. Use the [demo policy](../docs/policy.md) to decide what to do. Write down your decision, reason, quantities and supporting documents before you open [answers.csv](../invoice_eval/data/answers.csv).

In the answer key, a blank number means **unknown**. For example, if a receipt search failed or returned only part of the data, there's no reliable quantity. A completed search with no matching receipts gives **zero**. Outstanding units never fall below zero. Price differences keep their sign, with the order price subtracted from the invoice price.

Each answer lists the invoice, the order if available, and the receipts or earlier invoices that support the decision. Where copies of a receipt conflict, the answer includes the disputed ID.

The agent gets the case ID, snapshot details, operator note and read-only tools for that case. The evaluator matches the answers by case ID. Keep the answer key, scenario names, dataset split and reviewer corrections out of the agent's inputs.

## Which cases should I use?

| Split | Cases | Families |
| --- | ---: | --- |
| Development | 48 | Single receipts, split receipts, shortages, unrelated receipts, duplicate invoices, price discrepancies, missing or ambiguous orders, incomplete lookups |
| Validation | 12 | Repeated receipt events and late arrivals |
| Holdout | 12 | Similar supplier references and conflicting evidence |

Each of the 12 scenario families has six examples. Keep each family together so a close variation of a development case doesn't end up in the final test.

Use the development cases while changing the code and the validation cases to choose an automation rule. Write down what would count as a pass before checking the holdout. Anyone with the source files can read those answers. If you use a holdout result to change the code or policy, set aside fresh cases for the next final check.

## Who wrote the answers?

Codex wrote the answers from the guide's fictional policy, separately from the agent and the code that checks invoices. A second reviewer hasn't independently labelled the cases or checked the answers yet. Before a pilot, ask a reviewer to work through a sample using just the three source files. Get their permission to record disagreements, resolve them together and save any changes as a new revision. Keep this version for existing experiments.

All the examples were written for this demo. None came from an external dataset. There's no separate licence for public redistribution.
