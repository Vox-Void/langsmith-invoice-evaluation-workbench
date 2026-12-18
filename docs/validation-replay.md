# Invoice review decision

**Keep reviewing invoices for now. These examples can’t tell us how often a real invoice would be cleared by mistake.**

First receipt → All receipts · Split deliveries · 18 Dec 2026 10:46 UTC

12 cases · 1 trial per case · Done · Dataset version `966da6341d934bcd`

## Which invoices would skip review?

Each invoice counts once. To skip review, it has to qualify on every run of the candidate version. This preview leaves the review queue unchanged.

| Measure | Count | Rate | Case IDs |
| --- | ---: | ---: | --- |
| Would skip review | 4/12 | 33.3% | 107, 150, 120, 146 |
| Cleared by mistake | 0/4 | 0.0% | None |
| Valid invoices still reviewed | 4/8 | 50.0% | 114, 130, 161, 123 |

Estimated error rate for invoices that skip review (95% Wilson interval) · 0.0% to 49.0%

Policy conflicts · None

Missing comparisons · None

## How did the two versions compare?

Each trial counts separately here.

| Metric | Baseline passes | Candidate passes | Improved | Regressed | Still wrong | Still correct | Incomplete |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Agent recommendation | 7/12 | 12/12 | 5 | 0 | 0 | 7 | 0 |
| Decision after policy check | 2/12 | 12/12 | 10 | 0 | 0 | 2 | 0 |
| Primary reason | 7/12 | 12/12 | 5 | 0 | 0 | 7 | 0 |
| Supporting documents | 6/12 | 12/12 | 6 | 0 | 0 | 6 | 0 |
| Quantities & cents | 6/12 | 12/12 | 6 | 0 | 0 | 6 | 0 |
| All five checks | 2/12 | 12/12 | 10 | 0 | 0 | 2 | 0 |

## Results by case

A case passes if it gets all five checks right.

- **Regressed** · None
- **Still wrong** · None
- **Incomplete** · None
- **Improved** · 114, 147, 107, 130, 150, 120, 109, 123, 146, 108
