# Should split deliveries skip manual review?

**I’d keep the manual check for now.** Reading the second receipt fixed the mistake in case B. But only four invoices in the validation set qualified for automatic clearance. Even with all four decisions right, it’s too early to say how often the agent might make a mistake.

## What I tested

I wanted to see whether reading every page of receipts would fix split deliveries without hiding real shortages. Two cases show why it matters.

- **Case B** has receipts for 80 and 20 units. Both belong to the same order line, so the full delivery is accounted for.
- **Case C** also has receipts for 80 and 20 units. The second one belongs to a different line. We’re still 20 units short on this invoice.

I compared **First receipt** with **All receipts**. Both use the same rules. I also ran **Rules only**, which reads the saved records directly, to see whether the agent added anything on these cases.

## How the two versions did

Each cell shows the number of correct results for **First receipt** followed by **All receipts**. The first two rows are part of the development set, so they don’t count as extra examples.

| Dataset and version | Cases | Agent recommendation | After the policy check | Passed all five checks |
| --- | ---: | ---: | ---: | ---: |
| Receipt pair · `afd36656` | 2 | 1 → 2 | 1 → 2 | 1 → 2 |
| Demo A to F · `ee78664d` | 6 | 5 → 6 | 4 → 6 | 4 → 6 |
| Development · `4a7e13c9` | 48 | 41 → 48 | 35 → 48 | 35 → 48 |
| Validation · `966da634` | 12 | 7 → 12 | 2 → 12 | 2 → 12 |

Every run finished. No case went from right to wrong. **Rules only** matched **All receipts** throughout. Getting all the records made the difference here. It’s still an open question whether a live model could help a reviewer make sense of a messy note.

I ran each case once on 17 December 2026 using an in-memory SQLite database with tracing off. To repeat the comparison, select one trial in **Run evaluation**. The run used policy `ap-demo-v1`, tools `snapshot-v1` and the [five checks](policy.md) in `exact-v1`.

## What would happen in the review queue?

Eight of the 12 validation invoices should have cleared. I tried two policies to see how many of those eight would still land on a reviewer’s desk.

| Policy | Invoices that skip review | Incorrectly cleared | Valid invoices still sent for review |
| --- | ---: | ---: | ---: |
| Split deliveries | 4/12 (33.3%) | 0/4 (0%) | 4/8 (50%) |
| All deliveries | 8/12 (66.7%) | 0/8 (0%) | 0/8 (0%) |

The app first decides which invoices qualify, then checks those decisions against the answer key. Every trial has to finish its lookups, recommend clearance and pass the independent checks. The split delivery rule also needs at least two different receipts that count towards the order.

Cases **107, 150, 120 and 146** met that extra condition. The other four valid invoices would still go to a reviewer. [See the full list](validation-replay.md).

Four examples leave a lot of room for error. The 95% Wilson interval for the error rate runs from 0% to 49%. The validation set only covers repeated receipt records and late postings. A second reviewer still needs to check the answers. I haven’t scored the 12 holdout cases yet.

## What I’d ask a reviewer to try

1. With their permission, take notes while they label a few invoices without seeing the answer key. Talk through any disagreements.
2. Ask them to compare the two versions, decide whether split deliveries should skip review and show which receipt influenced their decision. Have them save one correction.
3. Record how long it took and where they needed help. Make one change based on their feedback, then try again with case 128. It has two deliveries of 24 units each.
4. Agree on an acceptable error rate and a minimum sample size before looking at the holdout. Keep manual review in place if the run is incomplete, a policy check fails or the agent clears an invoice incorrectly.

Nobody has taken part in a pilot yet. During the pilot, a person will make every decision.

| Date and reviewer role | Permission to take notes | Time and outcome | Evidence and correction | What was unclear | Change and retest |
| --- | --- | --- | --- | --- | --- |
| | | | | | |
