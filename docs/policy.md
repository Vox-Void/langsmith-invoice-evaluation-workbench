# How the workbench checks an invoice

Under the demo policy, `ap-demo-v1`, each invoice covers one line of a purchase order for goods priced in rand (ZAR). Clearing the invoice closes the check in the demo queue. The app can't make payments.

## What counts as a delivery?

In case B, two receipts cover the full order. In case C, the second receipt belongs to another order line. The first invoice can clear, but the second is still 20 units short.

The workbench counts a receipt only if it matches the supplier, order and line, and was posted by the time the case was saved. It counts each receipt ID once. If two copies of the same ID disagree, a reviewer has to resolve the conflict, even if one copy points to a different line.

A complete search with no matching receipts gives **zero** units received. If the search fails or returns only part of the data, the quantity is **unknown**. When the quantity is known, the app subtracts it from the invoiced quantity to find how many units are still due. If more units arrived than expected, it shows zero outstanding and asks for a review.

## What else does the app check?

**Duplicate invoices.** The app looks for an earlier invoice that was accepted for the same supplier and currency. It compares just the letters and digits in each invoice number and ignores capitalisation. It skips the current invoice and records the search even if it finds nothing.

**Prices.** The app works in whole cents. It subtracts the order price from the invoice price per unit, then multiplies the difference by the invoiced quantity. In case F, the supplier charged R52 per unit against an agreed R50. Across 100 units, that's R200 extra.

## Which decision takes priority?

| Priority | What the app found | Decision |
| --- | --- | --- |
| 1 | Unsupported currency, missing or unclear order link, incorrect order quantity, conflicting receipts, excess units or an incomplete check | `manual_review` |
| 2 | An earlier invoice matches | `hold` while the team checks for duplicate billing |
| 3 | The unit prices differ | `hold` while purchasing checks the price |
| 4 | Some units are still due | `hold` while receiving checks the delivery |
| 5 | All checks passed | `clear_check` |

The first matching row gives the main reason. The app still shows any other issues it found.

The app checks the full case independently of the agent. Before it can clear an invoice, every lookup must finish and the agent's quantities, price differences, reason and document IDs must match those checks. Any conflicting finding blocks clearance. If the agent misses a page of receipts, the invoice goes to a reviewer even if the agent suggested a hold.

The app saves the reviewer's decision separately. Only confirmed corrections with no outstanding dispute can go into the regression set.

## How `exact-v1` scores a run

The [scorer](../invoice_eval/evaluators.py) checks five things against the [answer key](../fixtures/README.md).

1. Did the agent recommend the right action?
2. Did the app reach the right decision after the policy check?
3. Did the agent give the right main reason?
4. Did it cite the right documents? The IDs must exist in the case and match the answer key exactly, in any order. Missing, extra or repeated IDs fail this check.
5. Did it get the numbers right? The invoiced, received and outstanding quantities and both price differences must match exactly. Zero and unknown count as different answers.

The app compares the same case snapshot and trial across both versions. For the check you've selected, a change from fail to pass is an improvement. A change from pass to fail is a regression. If either run fails or a result or score is missing, the comparison is incomplete.

Reviewers can also rate the explanation. A score of 0 means it was unusable, 1 means they had to reopen the records and 2 means they could act on it straight away. This rating doesn't affect the five checks.
