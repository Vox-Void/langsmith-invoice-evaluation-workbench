# LangSmith Invoice Evaluation Workbench

**Can an invoice agent safely clear split deliveries without a human review?** This Python workbench uses LangSmith to trace evidence retrieval, compare agent versions on frozen examples and attach reviewer feedback to the run that produced a decision.

The Streamlit app lets an accounts-payable lead inspect failures, correct a recommendation, add it to a regression set and replay a proposed automation policy. It uses synthetic data and never initiates payments.

[Validation results](docs/validation-replay.md) · [LangSmith walkthrough](docs/langsmith.md) · [Scoring rules](docs/policy.md) · [Release decision](docs/decision.md)

## One failure worth inspecting

In **case B**, the invoice and purchase order both specify 100 units at R50. The first delivery contained 80 units. A second receipt accounted for the remaining 20.

| Investigator | Receipts retrieved | Units | Proposal | After the policy check |
| --- | --- | ---: | --- | --- |
| First receipt | GR-01 | 80 | Hold | Manual review |
| All receipts | GR-01, GR-02 | 100 | Clear | Clear |

The baseline stopped while another page of receipts was available. The independent policy check detected incomplete evidence. The original error remains visible for evaluation even when the policy intervenes.

## Results and release decision

The scripted candidate improved proposed-route accuracy from **41/48 to 48/48** on development cases and **7/12 to 12/12** on validation cases. The rules-only benchmark also got all 60 right. These are local deterministic results. Live model performance and hosted LangSmith runs are unverified.

Replaying split-delivery automation selected **4 of 12** validation cases. None of the four were wrong, but the 95% Wilson interval for the error rate extends to 49%. **Keep human review in place.** The 12 holdout cases remain unscored.

## Quick start

From the repository root with [uv](https://docs.astral.sh/uv/) installed, run these commands on Windows, macOS or Linux.

```sh
uv sync --locked --python 3.12
uv run --locked python receipt_smoke.py
uv run --locked python -m pytest -q
uv run --locked python main.py --server.port 8517
```

Open [the local workbench](http://127.0.0.1:8517) while the server runs. If it is already running, use the link directly. The launcher invokes Streamlit. The equivalent command is `.\.venv\Scripts\python.exe -m streamlit run app.py --server.port 8517`. Run only one app on that port.

For a dependency-free preview, run `python receipt_smoke.py`. The deliberate baseline failure on B produces `Passed cases: {'baseline': 1, 'candidate': 2}`.

With no `DATABASE_URL`, the first page load applies migrations to `.local/workbench.db`, seeds six queue entries and a completed comparison, and starts one background worker. Reviews and results survive a refresh or restart. Source reload is disabled, so restart the server after code changes. No external services or API keys are needed. Keep the local database and the ignored `.env` private.

## How LangSmith fits

| Capability | Implementation |
| --- | --- |
| Tracing | [Root investigation](invoice_eval/remote.py) with child runs for [four read-only tools](invoice_eval/tools.py). The trace shows the evidence returned on each page. |
| Experiments | Two versions run on the same frozen examples. [Five deterministic checks](invoice_eval/evaluators.py) score proposal, gated route, reason, cited documents and exact quantities and cents. |
| Human feedback | A review and its [feedback outbox entry](invoice_eval/reviews.py) commit together. Retries reconcile the same feedback ID against the original run. |
| Regression testing | [Import SDK results](invoice_eval/remote_import.py) into the app, inspect a failure, then publish a new dataset revision from confirmed corrections. |

The local demo works offline. For an account-backed comparison, follow the [LangSmith setup](docs/langsmith.md) and run `uv run --locked python -m invoice_eval.remote --cases A B --save-to-workbench` after the first app launch. This sends synthetic examples to the configured workspace. The default pair uses no paid model calls.

## Five-minute walkthrough

1. **Review queue** opens INV-B. Compare the source documents with the cited IDs, received and missing quantities, original proposal and policy route. Case A is a genuine shortage. Case D has an unavailable receipt service. Retrying makes a new attempt against the same frozen evidence, so that timeout is reproducible.
2. Choose **Correct decision** on B. Check the suggested route, reason, quantity and documents against both receipts. Enter a reviewer alias, save, then choose **Add to regression set**. A disputed correction stays open for adjudication. Use **Record another verdict** to resolve it. Explanation preferences are separate from factual labels.
3. In **Run evaluation**, choose **Reviewed corrections** or **Receipt pair**, keep **First receipt** as baseline and **All receipts** as candidate, then run. Select **Improved** and **Inspect** to see the missed page, reference, tool events and both decisions. Corrections on simulated attempts leave the queue unchanged.
4. For a deliberate regression, reverse the two versions on the receipt pair. Filter **Regressed** and inspect B. For a different split delivery, select case 128 in **Development**. Change the comparison metric to see evidence and numeric differences.
5. Compare **Split deliveries** and **All deliveries** under **Automation replay** on **Validation**. The app counts each case once, requiring every candidate trial to qualify. A missing trial makes the result provisional. A zero denominator produces “Rate unavailable”.
6. Choose **Download decision record** to keep the counts, affected cases, uncertainty and release blockers for the selected policy. The Markdown report excludes private trace links and reviewer comments.

The [decision record](docs/decision.md) includes a pilot worksheet. The [saved validation replay](docs/validation-replay.md) shows the exported counts and case IDs.

## PostgreSQL and separate worker

Use PostgreSQL for a shared pilot. Copy `.env.example` to `.env` if you do not already have one. Fill in `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` and `DATABASE_URL`. For the local Compose service use `postgresql+psycopg://USER:PASSWORD@127.0.0.1:5432/DB` with URL-encoded credentials. Use the database host reachable by both processes for a remote deployment. Changing the database selects a separate store.

```powershell
docker compose up -d --wait db
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic check
.\.venv\Scripts\python.exe -m invoice_eval.seed_demo
.\.venv\Scripts\python.exe main.py --server.port 8517
```

In a second terminal at the same project root run the worker.

```powershell
.\.venv\Scripts\python.exe -m invoice_eval.worker
```

The PostgreSQL default is an external worker. To test its restart, stop the worker, queue a comparison and refresh. Restart it and check that each case, version and trial has one result. Expired five-minute leases can be reclaimed. For the same workflow with SQLite, set `WORKER_MODE=external` before starting the app. The seed is idempotent and never invokes the cloud.

Migrations, stale writes, correction replay, retry and reseeding were verified against a temporary PostgreSQL 17.12 instance on Windows. Docker Compose itself was not run here. Local mode requires a loopback address. For a shared installation, follow the [private pilot guide](docs/pilot.md) to configure sign-in, invited reviewers and persistent storage. No public endpoint, reviewer account or hosted pilot has been created.

## Optional services

- [LangSmith setup and verification](docs/langsmith.md) covers the trace, feedback and SDK comparisons. With tracing enabled, new investigations use remote run IDs. Feedback is saved with the reviewer event and retried using a stable ID. Existing untraced attempts remain local. Retry a queue item for a new traced attempt.
- Set both `OPENAI_MODEL` and `OPENAI_API_KEY` to offer **Live model**. Use a model supporting Responses API function calls. Only selecting that version invokes the provider. Limit live runs to six case-trials, up to eight lookups and ten model calls per investigation. Each call permits up to 750 output tokens. A call may incur charges. Set provider-side spending limits before any shared pilot.
- With no Git executable or commit, runs record `unversioned`. A deployment can supply `GIT_COMMIT` from its build system.

The SDK tests run offline with simulated uploads and model responses. No live model or hosted LangSmith scores are claimed. The [fixture notes](fixtures/README.md) describe the 72 cases, label provenance and review still needed. The [policy and scorers](docs/policy.md) describe the fictional decision rules.

## Code map

| Files | Purpose |
| --- | --- |
| `receipt_smoke.py`, `trace_smoke.py`, `eval_smoke.py` | The small local comparison and opt-in cloud checks |
| `invoice_eval/domain.py`, `fixtures.py`, `data/` | Frozen evidence and separate answer keys |
| `policy.py`, `tools.py`, `agent.py`, `investigate-v1.txt` in `invoice_eval/` | Independent checks, investigation and versioned instructions |
| `storage.py`, `reviews.py`, `experiments.py`, `worker.py` in `invoice_eval/` | Transactions, durable work and feedback |
| `app.py`, `style.css`, `invoice_eval/views.py`, `invoice_eval/evaluation_ui.py` | Three screens |
| `migrations/`, `tests/`, `uv.lock` | Database setup, regression tests and dependency versions |
