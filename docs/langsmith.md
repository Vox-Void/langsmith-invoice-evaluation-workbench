# Try the receipt example in LangSmith

If you want to see why the baseline missed 20 units on invoice B, start with the trace below. You can also [run the demo locally](../README.md) without a LangSmith account.

These commands send synthetic cases, tool results and feedback to your LangSmith workspace. Use a private workspace, keep real invoice details and personal information out of the examples and comments, and leave the reports in `.local/langsmith/`. Git ignores that folder.

## Set up a PowerShell session

Follow the [local setup instructions](../README.md#try-it-locally) to install the dependencies. From the project folder, set your tracing project name and enter your API key at the prompt. If you use a LangSmith agent environment, use its tracer session name.

```powershell
$env:LANGSMITH_TRACING = "true"
$env:LANGSMITH_PROJECT = "ap-invoice-workbench-dev"
$secret = Read-Host "LangSmith API key" -AsSecureString
$env:LANGSMITH_API_KEY = [System.Net.NetworkCredential]::new("", $secret).Password
Remove-Variable secret
```

If your workspace uses a regional or private API endpoint, set `LANGSMITH_ENDPOINT`. If your key covers several workspaces, set `LANGSMITH_WORKSPACE_ID`. Start the app and worker with the same settings. To turn tracing off, set `LANGSMITH_TRACING=false` and restart both.

## Find the missing receipt

Run these two scripts. Neither calls a model.

```powershell
.\.venv\Scripts\python.exe trace_smoke.py
.\.venv\Scripts\python.exe eval_smoke.py
```

1. Find the run ID printed by `trace_smoke.py` in your tracing project. Expand `list_receipts`. You should see just GR-01 for 80 units, which explains why the baseline suggested a hold. Back on the parent run, look for `reviewer_agrees = 0` and the comment about the remaining 20 units on GR-02. Each run creates a new review. If you're unsure whether LangSmith received it, check the printed feedback ID before running the script again.
2. Open the `ap-receipt-pair-v1` dataset and compare the two experiments from `eval_smoke.py` by example. Both versions should pass all three checks on A. On B, the baseline should fail the decision, evidence and quantity checks. The candidate should pass all three. The script stops if the examples in LangSmith differ from the local cases.

The experiment script prints the path to a JSON report. It records the UTC start time, SDK version, dataset and experiment IDs, any private experiment links, and each example's run ID, times, outputs and scores. Check the results in your workspace before reporting them. The offline tests use the SDK with network requests blocked and simulated run IDs.

For the LangSmith APIs behind these scripts, see [tracing](https://docs.langchain.com/langsmith/annotate-code), [feedback](https://docs.langchain.com/langsmith/attach-user-feedback), [datasets](https://docs.langchain.com/langsmith/manage-datasets-programmatically) and [evaluation](https://docs.langchain.com/langsmith/evaluate-llm-application).

## Compare the versions used in the app

Pick one command. The first compares **First receipt** with **All receipts** on cases A to F. The second compares **Rules only** with **All receipts** on A and B. The last two also save the results in the app.

```powershell
.\.venv\Scripts\python.exe -m invoice_eval.remote
.\.venv\Scripts\python.exe -m invoice_eval.remote --cases A B --baseline rules --candidate candidate
.\.venv\Scripts\python.exe -m invoice_eval.remote --cases A B --save-to-workbench
.\.venv\Scripts\python.exe -m invoice_eval.remote --regression --save-to-workbench
```

For either of the last two commands, [set up the database](../README.md#try-it-locally) first. To use `--regression`, save a confirmed correction in the app and choose **Add to regression set**. The comparison uses the latest saved label for each case snapshot.

The SDK runs one version at a time with the same [five checks](policy.md) as the app. Each version gets the same snapshot, and only the evaluator sees the answer key. A hash of the snapshots and answers forms part of the dataset name. Rerunning the command creates new experiments on the same examples. The holdout stays out of these comparisons.

With `--save-to-workbench`, the importer checks the example IDs, snapshot hashes, answer hashes and scores. It saves both experiments in one transaction, so the worker doesn't run them again. Without this flag, the JSON report is the only local copy.

After importing the receipt pair, refresh the app and choose the **LangSmith** entry under **Saved comparisons**. Open B and correct the baseline's recommendation. The worker sends that feedback to the original run in its experiment. It checks the feedback ID and contents in LangSmith before marking the review as synced. Standalone traces use your configured project.

## What happens if you change workspaces?

The workbench records a fingerprint of the endpoint, project and workspace when you queue a comparison. If you leave out the workspace ID, the fingerprint also depends on the API key. Set the workspace ID before queuing work if you plan to rotate keys.

- If you queue a job with tracing off, restarting the worker won't turn tracing on for that job.
- If the worker points to a different destination, it runs the comparison without uploading traces. A live model can still call its provider.
- Pending feedback waits for the original destination. Older runs without a fingerprint keep their feedback locally.
- The workbench supports one destination. Setting `LANGSMITH_RUNS_ENDPOINTS` or `LANGCHAIN_RUNS_ENDPOINTS` disables the integration.

## Using a live model

Set `OPENAI_API_KEY` and `OPENAI_MODEL` only if you want to try `--candidate live` or `--baseline live`. Either option sends synthetic case details to OpenAI and may incur charges. A live comparison accepts up to six cases, with at most eight evidence lookups and ten model calls per case.
