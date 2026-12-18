# Invoice review decision

**Keep human review in place. These synthetic results alone cannot justify release.**

First receipt → All receipts · Split deliveries · 18 Dec 2026 10:46 UTC

Frozen revision `966da6341d934bcd` · 12 distinct cases · 1 trial(s) each · done

## Candidate replay

Every candidate trial must qualify. Counts below use distinct cases. All decisions remain in shadow mode.

| Measure | Count | Rate | Case IDs |
| --- | ---: | ---: | --- |
| Bypass review | 4/12 | 33.3% | 107, 150, 120, 146 |
| Wrong auto-clearances | 0/4 | 0.0% | — |
| Valid invoices retained | 4/8 | 50.0% | 114, 130, 161, 123 |

Wrong clearance rate, 95% Wilson interval · 0.0% to 49.0%

Policy conflicts · None

Missing comparisons · None

## Comparison by case and trial

| Metric | Baseline passes | Candidate passes | Improved | Regressed | Still wrong | Still correct | Incomplete |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Proposed route | 7/12 | 12/12 | 5 | 0 | 0 | 7 | 0 |
| Gated route | 2/12 | 12/12 | 10 | 0 | 0 | 2 | 0 |
| Primary reason | 7/12 | 12/12 | 5 | 0 | 0 | 7 | 0 |
| Supporting documents | 6/12 | 12/12 | 6 | 0 | 0 | 6 | 0 |
| Quantities & cents | 6/12 | 12/12 | 6 | 0 | 0 | 6 | 0 |
| All five checks | 2/12 | 12/12 | 10 | 0 | 0 | 2 | 0 |

## Cases to inspect

- Regressed on all five checks combined · None
- Still wrong on all five checks combined · None
- Incomplete on all five checks combined · None
- Improved on all five checks combined · 114 (trial 1), 147 (trial 1), 107 (trial 1), 130 (trial 1), 150 (trial 1), 120 (trial 1), 109 (trial 1), 123 (trial 1), 146 (trial 1), 108 (trial 1)
