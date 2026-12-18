# Should split deliveries bypass review?

**Keep human review in place.** The new retrieval logic corrected the missed second receipt. Only four validation cases qualified for the proposed shortcut, too few to establish a reliable error rate.

## Local comparison on 17 December 2026

The hypothesis was that reading every receipt page would clear valid split deliveries while preserving genuine holds. The scripted **First receipt** and **All receipts** versions use the same `ap-demo-v1` rules. Only receipt retrieval changes. The separate **Rules only** benchmark reads the snapshot directly.

The local worker ran one trial per case on in-memory SQLite with tracing disabled. Each cell shows correct cases for **First receipt → All receipts**, using `snapshot-v1` tools and the [five checks](policy.md) in `exact-v1`.

| Dataset and manifest | Cases | Proposed route | Gated route | All five checks |
| --- | ---: | ---: | ---: | ---: |
| Receipt pair · `afd36656` | 2 | 1 → 2 | 1 → 2 | 1 → 2 |
| Demo A–F · `ee78664d` | 6 | 5 → 6 | 4 → 6 | 4 → 6 |
| Development · `4a7e13c9` | 48 | 41 → 48 | 35 → 48 | 35 → 48 |
| Validation · `966da634` | 12 | 7 → 12 | 2 → 12 | 2 → 12 |

The pair and demo overlap development. No pair regressed or remained incomplete. **Rules only** matched **All receipts** throughout. These results establish the benefit of retrieving complete evidence. They provide no evidence of a model advantage.

To reproduce, run each comparison in the app with one trial. In B, the baseline saw only GR-01 for 80 units, proposed a hold and went to manual review. GR-02 supplied the remaining 20. In C, the second receipt belonged to another line, so the corrected version still held the invoice.

## Validation replay

The replay selects cases before reading their labels. Every candidate trial must have complete evidence and agreement on clearance between the proposal, independent checks and final route. The split policy also requires at least two distinct eligible receipts.

| Policy | Bypass / selected | Wrong / bypassed | Valid cases retained / valid |
| --- | ---: | ---: | ---: |
| Split deliveries | 4/12 (33.3%) | 0/4 (0%) | 4/8 (50%) |
| All deliveries | 8/12 (66.7%) | 0/8 (0%) | 0/8 (0%) |

The split policy selected cases 107, 150, 120 and 146. Its four retained valid cases fell outside the selected category. The descriptive 95% Wilson interval for wrong clearances spans 0% to 49% for the split policy. The synthetic validation set covers only repeated events and late postings. A second reviewer has yet to verify the labels. The 12 holdout cases remain unscored.

## Proposed shadow pilot

1. Invite an invoice reviewer to a private synthetic session. Ask permission to record observations. Have them label a sample without the answer key and resolve disagreements before the pilot.
2. Ask them to compare versions, decide whether to bypass review for split deliveries, cite the deciding record and save one correction. Time the task and note where they need help. A person decides every case.
3. Make one change based on their feedback. Repeat with development case 128, which has two deliveries of 24 units.
4. Agree on loss tolerance and minimum sample size before opening the holdout. Block release for any wrong clearance, incomplete comparison or policy violation.

### Session log

No pilot sessions have been recorded.

| Date and reviewer role | Consent | Completion and time | Evidence and correction | Confusion or permitted quote | Change and retest |
| --- | --- | --- | --- | --- | --- |
| | | | | | |
