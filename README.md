# LangSmith Invoice Evaluation Workbench

A supplier bills you for 100 units. The warehouse receipt shows 80. You’re about to put the invoice on hold when you spot a note from the receiving team.

> The last box arrived under a second delivery note.

That’s **case B**. The first version of the agent stopped after one receipt and missed the other 20 units. The second version found both receipts and recommended clearing the invoice.

**Would it still catch a real shortage?**

I built this Python app to find out. You can compare both versions in LangSmith, see which documents each one used and correct a decision in Streamlit. All 72 invoices are fictional. The app never sends payments.

## What changed?

Both versions use the same rules. The only difference is how many receipts they read.

| Version | Receipts it found | Units counted | Agent’s recommendation | Decision after the policy check |
| --- | --- | ---: | --- | --- |
| First receipt | GR-01 | 80 | Hold | Send for review |
| All receipts | GR-01 and GR-02 | 100 | Clear | Clear |

The first version missed a page of results. A separate policy check caught that and sent the invoice to a reviewer. The app keeps both decisions so you can see where the agent went wrong.

**Try case C next.** It also has a second receipt for 20 units, but those units belong to a different order line. The invoice should stay on hold.

## What the tests showed

| Cases | First receipt | All receipts | Rules alone |
| --- | ---: | ---: | ---: |
| Development | 41 of 48 correct | 48 of 48 | 48 of 48 |
| Validation | 7 of 12 correct | 12 of 12 | 12 of 12 |

These figures count correct recommendations before the policy check. I ran the comparison locally with two scripted versions and a rules-only benchmark. The rules did just as well once they had all the receipts. I haven’t measured how a live model performs or run a hosted LangSmith experiment yet.

**Would I let split deliveries skip review?** I’d keep the manual check for now. Only four of the 12 validation invoices would have skipped review. All four decisions were right, but four cases tell us very little about how often that could go wrong. I’ve kept 12 more cases aside for a final test.

[See which invoices qualified](docs/validation-replay.md) · [Read the full decision](docs/decision.md) · [Explore the sample data](fixtures/README.md)

## Try it locally

You’ll need [uv](https://docs.astral.sh/uv/). You can run the demo without API keys or a database server. Run these commands from the project folder.

```sh
uv sync --locked --python 3.12
uv run --locked python main.py --server.port 8517
```

Open [the workbench](http://127.0.0.1:8517). The first time you open it, you’ll see six invoices and a saved comparison. SQLite keeps your reviews and results in `.local/workbench.db` between sessions. Restart the server after editing the code.

### Follow the missing 20 units

1. Open **INV-B** in **Review queue**. Look at GR-02, then check which receipts the agent cited.
2. Choose **Correct decision**. Check that both receipts are listed and the total is 100. Enter your reviewer alias, click **Save review**, then **Add to regression set**.
3. Open **Run evaluation** and choose **Reviewed corrections**. Keep **First receipt** as the baseline and **All receipts** as the candidate. Click **Run comparison**.
4. Click **Improved**, then **Inspect**. You’ll see exactly what each version found. Reviews you make here stay separate from the original queue.
5. Run another comparison on **Validation**. Under **Automation replay**, switch between **Split deliveries** and **All deliveries** to see which invoices would skip review. Click **Download decision record** to save the results.

To see a regression, swap the baseline and candidate on **Receipt pair**, then click **Regressed**.

### Run the tests

```sh
uv run --locked python -m pytest -q
```

For a quick look with just Python, run `python receipt_smoke.py`. The baseline deliberately fails case B. The last line should read `Passed cases: {'baseline': 1, 'candidate': 2}`.

## Where LangSmith comes in

- **Traces** show which [tools](invoice_eval/tools.py) the agent called and what came back. In case B, you can see the first version stop even though another page was available.
- **Experiments** run both versions on the same saved cases. The [scorers](invoice_eval/evaluators.py) check the recommendation, the final decision, the reason, the supporting documents and the numbers.
- **Reviewer feedback** goes back to the original run. If LangSmith is offline, the [review service](invoice_eval/reviews.py) saves the correction locally and retries with the same feedback ID.

After you’ve opened the local app once, follow the [LangSmith setup guide](docs/langsmith.md). This command sends cases A and B to your workspace and [brings the results back into the app](invoice_eval/remote_import.py).

```sh
uv run --locked python -m invoice_eval.remote --cases A B --save-to-workbench
```

The default comparison makes no model calls. To try **Live model**, set `OPENAI_MODEL` and `OPENAI_API_KEY` and choose a model that supports Responses API function calls. Your provider may charge for those calls. Each comparison allows up to six live investigations. Each investigation allows eight lookups and ten model calls, with up to 750 output tokens per call.

## Running a shared pilot

For a shared installation, use PostgreSQL and follow the [private pilot guide](docs/pilot.md) to set up sign-in. Local mode only accepts connections from your computer.

Copy `.env.example` to `.env` if you don’t already have one. Set `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` and `DATABASE_URL`. Keep `.env` private. For the local Compose service, use `postgresql+psycopg://USER:PASSWORD@127.0.0.1:5432/DB` with URL-encoded credentials.

```sh
docker compose up -d --wait db
uv run --locked python -m alembic upgrade head
uv run --locked python -m alembic check
uv run --locked python -m invoice_eval.seed_demo
uv run --locked python main.py --server.port 8517
```

In a second terminal, start the worker from the same folder.

```sh
uv run --locked python -m invoice_eval.worker
```

The app and worker both need access to the same database. If the worker stops, new comparisons wait in the queue. Restart it to pick them up. Running the demo setup again preserves existing reviews.

I tested the migrations, concurrent reviews, retries and saved corrections on PostgreSQL 17.12 on Windows. I haven’t tested the Docker Compose setup or run a hosted pilot.

## A few places to start in the code

- [Agent](invoice_eval/agent.py) and [policy checks](invoice_eval/policy.py) show how the app keeps a recommendation separate from the final decision.
- [Experiments](invoice_eval/experiments.py) and [scoring rules](docs/policy.md) explain how the app compares the same invoice across versions.
- [Streamlit app](app.py), [review queue](invoice_eval/views.py) and [evaluation screens](invoice_eval/evaluation_ui.py) cover the reviewer’s workflow.
