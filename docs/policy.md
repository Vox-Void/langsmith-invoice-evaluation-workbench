# Invoice checks under `ap-demo-v1`

This fictional policy covers one ZAR goods invoice matched to one purchase order line. Clearing closes a check in a synthetic queue. The workbench never initiates payment.

## What counts as evidence

- Use the frozen snapshot. Count each receipt ID once. Copies with conflicting details require manual review, even when one copy points to a different line.
- Count posted receipts for the same supplier, order and line with a posting time at or before the snapshot. A complete search with no eligible receipts gives zero. A failed or incomplete search leaves the quantity unknown. Outstanding units equal the invoiced quantity less received units, with a minimum of zero.
- Search accepted prior invoices from the same supplier in the same currency. Ignore case and remove non-alphanumeric characters from the invoice number. Exclude the current invoice. Retain the query even when it finds no matches.
- Compare integer cents exactly. Subtract the order unit price from the invoice unit price and multiply that signed difference by the invoiced quantity. In case F, an extra R2 per unit adds R200 across 100 units.

## How the route is chosen

| Priority | Condition | Route |
| --- | --- | --- |
| 1 | Unsupported currency, missing or ambiguous order, order quantity mismatch, conflicting receipts, excess units or unresolved lookup | `manual_review` |
| 2 | Matching prior invoice | `hold` for duplicate investigation |
| 3 | Unit prices differ | `hold` for purchasing |
| 4 | Outstanding units | `hold` for receiving |
| 5 | Every check passed | `clear_check` |

The first applicable condition sets the primary reason. Other findings remain visible. The policy gate checks the entire snapshot independently of the proposal. A clearance requires complete lookups, matching quantities, cents, reason and document IDs, and no conflicting findings. Missing pages force review even when a partial result suggests a hold. A human verdict is recorded separately. Only a confirmed, undisputed correction can enter a new regression set.

## How `exact-v1` scores a run

The [scorer](../invoice_eval/evaluators.py) compares five fields or groups against the [reference answers](../fixtures/README.md).

1. Proposed route.
2. Final route after the gate.
3. Primary reason in the proposal.
4. Proposed citations. The IDs must exist in the snapshot and exactly match the reference after sorting. Missing, extra or repeated IDs fail. References include the invoice, available order and relevant receipts or prior invoices. A conflict cites the disputed receipt.
5. Proposed invoice, received and outstanding quantities and both price differences. Unknown differs from zero.

Comparisons pair the same snapshot and trial. For the selected metric, a change from fail to pass is an improvement and the reverse is a regression. A missing result, failed run or missing score makes the pair incomplete. Reviewer ratings measure whether the explanation is unusable (0), requires reopening records (1) or is actionable (2). They never change the factual score.
