# Optional LangSmith verification

The local workbench runs without an account. The commands below send synthetic case data, tool results and feedback to the configured workspace. Keep receipts, reviewer comments and credentials free of personal or business data. Use a private workspace and leave the reports in the ignored `.local/langsmith/` directory.

## Set up a PowerShell session

Install the locked dependencies using the project README. Use the tracing project name for your LangSmith workspace or the tracer session name of its agent environment. See [custom instrumentation](https://docs.langchain.com/langsmith/annotate-code) and [feedback on runs](https://docs.langchain.com/langsmith/attach-user-feedback).

```powershell
$env:LANGSMITH_TRACING = "true"
$env:LANGSMITH_PROJECT = "ap-invoice-workbench-dev"
$secret = Read-Host "LangSmith API key" -AsSecureString
$env:LANGSMITH_API_KEY = [System.Net.NetworkCredential]::new("", $secret).Password
Remove-Variable secret
```

Set `LANGSMITH_ENDPOINT` if the workspace uses a regional or private API endpoint. Set `LANGSMITH_WORKSPACE_ID` if your key covers multiple workspaces. Start the app and worker with the same settings. Set `LANGSMITH_TRACING=false` and restart them to disable tracing.

The app records a fingerprint of the selected endpoint, project and workspace with new comparisons. Without a workspace ID it binds that fingerprint to the API key, so set the workspace ID before queuing work if you expect to rotate keys. The workbench uses a single destination. Setting `LANGSMITH_RUNS_ENDPOINTS` or `LANGCHAIN_RUNS_ENDPOINTS` disables its LangSmith integration.

A comparison queued with tracing off stays untraced after a worker restart. If the worker's destination differs, it still executes the selected investigator without uploading traces. A live investigator can still call its model provider. Feedback for an existing trace stays pending until the original destination is active. Legacy traces without a fingerprint stay local with any pending feedback unsent.

## Check the receipt pair

These two commands run deterministic code and make no model calls.

```powershell
.\.venv\Scripts\python.exe trace_smoke.py
.\.venv\Scripts\python.exe eval_smoke.py
```

1. Open the printed root run in the tracing project. Its `list_receipts` child should show GR-01 with 80 units. The original proposal should be a hold. Find `reviewer_agrees = 0` on the root and check the comment about GR-02. Each invocation creates a new review. If delivery is uncertain, check the printed feedback ID before repeating the command.
2. Select both experiments for dataset `ap-receipt-pair-v1`. Compare by example. Both implementations should pass all three checks for A. For B, the baseline should fail route, evidence and quantity. The candidate should pass all three. The script reads the examples back and aborts if an existing dataset differs from the fixtures. See [dataset management](https://docs.langchain.com/langsmith/manage-datasets-programmatically) and [SDK evaluation](https://docs.langchain.com/langsmith/evaluate-llm-application).

The JSON report includes the UTC start time, SDK version, dataset and experiment identifiers, private experiment URLs when supplied by the SDK, and each example's run ID, times, outputs and scores. Record actual hosted results only after checking them in the workspace. The offline test suite uses the installed SDK with network requests blocked and simulated remote IDs.

## Evaluate the workbench investigator

```powershell
.\.venv\Scripts\python.exe -m invoice_eval.remote
.\.venv\Scripts\python.exe -m invoice_eval.remote --cases A B --baseline rules --candidate candidate
.\.venv\Scripts\python.exe -m invoice_eval.remote --cases A B --save-to-workbench
.\.venv\Scripts\python.exe -m invoice_eval.remote --regression --save-to-workbench
```

The default compares the first receipt against all receipts on A through F. The regression command requires a migrated, seeded database and at least one adjudicated correction added to the regression set. It takes the latest label for each reviewed snapshot. Each dataset name includes a hash of the selected snapshots and reference answers. Rerunning a comparison creates new experiments on the same verified examples. The locked holdout is excluded.

The SDK runs the same investigator and five scorers as the app, sequentially. The target gets the frozen snapshot selected by ID. Only the evaluator sees the reference.

Add `--save-to-workbench` to save both experiments to the migrated workbench database. The importer checks that the example IDs, snapshot hashes, reference hashes and scores agree before saving the pair in one transaction. The worker skips these completed runs. Refresh the app and choose the **LangSmith** entry under **Saved comparisons**. Inspect B and correct the baseline proposal. The outbox targets the SDK run ID within its original experiment and verifies the stable feedback ID and payload before marking the review synced. Standalone traces use the configured project. Without the flag, the CLI saves the JSON report only.

Selecting `--candidate live` or `--baseline live` also sends the synthetic investigation to OpenAI and can incur model charges. Configure `OPENAI_API_KEY` and `OPENAI_MODEL` only for that step. Each live comparison accepts at most six cases. Each investigation allows eight evidence lookups and up to ten model calls.
