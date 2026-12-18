"""Opt-in LangSmith traces, feedback and SDK experiments on synthetic cases."""

import argparse
import asyncio
import hmac
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import langsmith as ls
from langsmith.utils import LangSmithError, LangSmithNotFoundError

from .domain import Case, Investigation, Reference, Snapshot
from .storage import digest


def enabled() -> bool:
    return (
        os.getenv("LANGSMITH_TRACING", "").lower() == "true"
        and bool(os.getenv("LANGSMITH_API_KEY", "").strip())
        and bool(os.getenv("LANGSMITH_PROJECT", "").strip())
        and not os.getenv("LANGSMITH_RUNS_ENDPOINTS")
        and not os.getenv("LANGCHAIN_RUNS_ENDPOINTS")
    )


def _endpoint() -> str:
    url = os.getenv("LANGSMITH_ENDPOINT", "").strip() or "https://api.smith.langchain.com"
    return url.rstrip("/")


def destination() -> str | None:
    """Pin a local job to the intended workspace without recording credentials."""
    if not enabled():
        return None
    project = os.environ["LANGSMITH_PROJECT"]
    workspace = os.getenv("LANGSMITH_WORKSPACE_ID", "").strip()
    target = digest([_endpoint(), project, workspace])
    if workspace:
        return target
    # For a single-workspace key the key itself selects the workspace. Bind
    # the destination to that credential, so switching accounts fails closed.
    return hmac.digest(os.environ["LANGSMITH_API_KEY"].encode(), target.encode(), "sha256").hex()


def matches_destination(metadata: dict) -> bool:
    expected = metadata.get("trace_destination")
    return bool(expected and expected == destination())


def configured_client() -> ls.Client:
    if not enabled():
        raise RuntimeError(
            "Set LANGSMITH_TRACING=true, LANGSMITH_API_KEY and LANGSMITH_PROJECT "
            "to opt in to LangSmith. Use a single endpoint. See docs/langsmith.md."
        )
    return ls.Client(
        api_url=_endpoint(),
        api_key=os.environ["LANGSMITH_API_KEY"],
        # An explicit empty ID prevents fallback to an unrelated local CLI profile.
        workspace_id=os.getenv("LANGSMITH_WORKSPACE_ID", "").strip(),
        timeout_ms=10000,
    )


def run_cli(task, *args):
    """Use a short setup hint and avoid printing provider responses or headers."""
    from dotenv import load_dotenv

    load_dotenv(interpolate=False)
    try:
        task(*args)
    except LangSmithError as exc:
        raise SystemExit(
            f"LangSmith returned {type(exc).__name__}. Check the endpoint, project, "
            "workspace and access settings. See docs/langsmith.md."
        ) from None
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None


def _project_id(client):
    return str(client.read_project(project_name=os.environ["LANGSMITH_PROJECT"]).id)


def trace_url(run_id: str, session_id: str | None = None) -> str | None:
    """Resolve an experiment or standalone root without sharing the run publicly."""
    if not enabled():
        return None
    client = configured_client()
    response = asyncio.run(
        client.runs.get_url(run_id, project_id=session_id or _project_id(client), trace_id=run_id)
    )
    return response.url


def send_feedback(
    feedback_id: str,
    run_id: str,
    payload: dict,
    *,
    session_id: str | None = None,
    client=None,
) -> None:
    """An ambiguous delivery stays pending until the same UUID is readable."""
    client = client or configured_client()
    try:
        existing = client.read_feedback(feedback_id)
    except LangSmithNotFoundError:
        # Omit trace_id so the SDK makes a synchronous request. Let the outbox
        # handle the next attempt, including a lost response after a commit.
        client.create_feedback(
            feedback_id=feedback_id,
            run_id=run_id,
            session_id=session_id or _project_id(client),
            key=payload["key"],
            score=payload["score"],
            comment=payload.get("comment"),
            stop_after_attempt=1,
        )
        existing = client.read_feedback(feedback_id)
    if (
        str(existing.run_id) != run_id
        or existing.key != payload["key"]
        or existing.score != payload["score"]
        or existing.comment != payload.get("comment")
    ):
        raise ValueError("Feedback ID already refers to a different review.")


def _summary(snapshot: Snapshot) -> dict:
    return {
        "case_id": snapshot.case_id,
        "revision": snapshot.revision,
        "note": snapshot.note,
        "snapshot_hash": digest(snapshot.model_dump(mode="json")),
    }


def _versions(version: str) -> dict:
    from .experiments import versions

    return {"implementation": version, **versions(version)}


def run_traced(snapshot: Snapshot, version: str, run_id: str) -> Investigation:
    from .agent import investigate

    client = configured_client()
    with (
        ls.tracing_context(enabled=True, client=client, parent=False),
        ls.trace(
            "investigate_invoice",
            run_id=run_id,
            inputs=_summary(snapshot),
            project_name=os.environ["LANGSMITH_PROJECT"],
            metadata=_versions(version),
        ) as root,
    ):
        result = investigate(snapshot, version)
        root.outputs = result.model_dump(mode="json")
    client.flush()
    return result


def _frozen_dataset(client, name, records):
    """Compare inputs and restricted references by ID, independent of row order."""
    wanted = {row["metadata"]["case_id"]: (row["inputs"], row["outputs"]) for row in records}
    if not records or len(wanted) != len(records):
        raise ValueError("A dataset needs distinct case IDs.")
    if not client.has_dataset(dataset_name=name):
        dataset = client.create_dataset(dataset_name=name)
        client.create_examples(dataset_id=dataset.id, examples=records)
    else:
        dataset = client.read_dataset(dataset_name=name)
    examples = list(client.list_examples(dataset_id=dataset.id))
    observed = {(e.metadata or {}).get("case_id"): (e.inputs, e.outputs) for e in examples}
    if len(examples) != len(records) or observed != wanted:
        raise ValueError("Dataset differs from frozen cases. Inspect it or use a new revision.")
    return dataset, examples


def experiments(name, records, targets, evaluator, *, client=None) -> dict:
    """Run both versions serially. Save actual IDs even if a later target fails."""
    client = client or configured_client()
    dataset, examples = _frozen_dataset(client, name, records)
    path = Path(".local/langsmith") / f"{ls.uuid7()}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "trace_destination": destination(),
        "started": datetime.now(UTC).isoformat(),
        "sdk": ls.__version__,
        "dataset": name,
        "dataset_id": str(dataset.id),
        "manifest_hash": digest(records),
        "experiments": {},
    }
    print("Experiment report", path)
    for target, metadata in targets:
        version = metadata["implementation"]
        results = client.evaluate(
            target,
            data=examples,
            evaluators=[evaluator],
            experiment_prefix=f"{name}-{version}",
            metadata=metadata,
            max_concurrency=0,
            disable_evaluator_tracing=True,
        )
        rows = {}
        report["experiments"][version] = {
            "id": str(results.experiment_id),
            "url": results.url,
            "metadata": metadata,
            "rows": rows,
        }
        for row in results:
            example = row["example"]
            run = row["run"]
            metrics = row["evaluation_results"]["results"]
            rows[example.metadata["case_id"]] = {
                "example_id": str(example.id),
                "snapshot_hash": example.inputs.get("snapshot_hash"),
                "label_hash": digest(example.outputs),
                "run_id": str(run.id),
                "started": run.start_time.isoformat(),
                "finished": run.end_time.isoformat() if run.end_time else None,
                "outputs": run.outputs,
                "failed": bool(
                    run.error
                    or (run.outputs or {}).get("error")
                    or not metrics
                    or any(m.score is None for m in metrics)
                ),
                "scores": {m.key: m.score for m in metrics},
            }
        client.flush()
        path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(version, results.experiment_id, results.url)
        if len(rows) != len(records) or any(row["failed"] for row in rows.values()):
            raise RuntimeError("Incomplete SDK experiment. Inspect the saved report.")
    return report


def compare_remote(cases: list[Case], baseline: str, candidate: str) -> dict:
    """Publish a content-addressed revision. The investigator receives only a snapshot."""
    from .agent import investigate
    from .evaluators import score
    from .experiments import IMPLEMENTATIONS

    if (
        baseline == candidate
        or {baseline, candidate} - IMPLEMENTATIONS.keys()
        or not 1 <= len(cases) <= 72
    ):
        raise ValueError("Choose distinct versions and between 1 and 72 cases.")
    if "live" in (baseline, candidate) and len(cases) > 6:
        raise ValueError("Limit live experiments to six synthetic cases.")
    if "live" in (baseline, candidate) and (
        not os.getenv("OPENAI_API_KEY") or not os.getenv("OPENAI_MODEL")
    ):
        raise ValueError("Set OPENAI_API_KEY and OPENAI_MODEL before running a live experiment.")
    if any(case.split == "holdout" for case in cases):
        raise ValueError("The remote demo excludes the locked holdout.")
    snapshots = {case.snapshot.case_id: case.snapshot for case in cases}
    records = [
        {
            "inputs": _summary(case.snapshot),
            "outputs": case.expected.model_dump(mode="json"),
            "metadata": {"case_id": case.snapshot.case_id},
        }
        for case in sorted(cases, key=lambda case: case.snapshot.case_id)
    ]
    revision = digest(records)[:16]

    def make_target(version):
        def target(inputs):
            return investigate(snapshots[inputs["case_id"]], version).model_dump(mode="json")

        return target

    def metrics(inputs, outputs, reference_outputs):
        scores = score(
            snapshots[inputs["case_id"]],
            Reference.model_validate(reference_outputs),
            Investigation.model_validate(outputs),
        )
        return [{"key": key, "score": value} for key, value in scores.items()]

    targets = [(make_target(v), _versions(v)) for v in (baseline, candidate)]
    return experiments(f"ap-workbench-{revision}", records, targets, metrics)


def main():
    from sqlalchemy import inspect
    from sqlalchemy.orm import Session

    from .experiments import IMPLEMENTATIONS, dataset
    from .fixtures import load_cases
    from .storage import Job, connect

    parser = argparse.ArgumentParser(description=__doc__)
    available = {case.snapshot.case_id: case for case in load_cases() if case.split != "holdout"}
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--cases",
        nargs="+",
        metavar="ID",
        default=list("ABCDEF"),
        choices=available,
        help="Synthetic development or validation IDs. Defaults to A through F.",
    )
    source.add_argument("--regression", action="store_true", help="Publish reviewed corrections")
    parser.add_argument("--baseline", default="baseline", choices=IMPLEMENTATIONS)
    parser.add_argument("--candidate", default="candidate", choices=IMPLEMENTATIONS)
    parser.add_argument(
        "--save-to-workbench",
        action="store_true",
        help="Save both successful experiments in the app.",
    )
    args = parser.parse_args()
    if args.save_to_workbench or args.regression:
        engine = connect()
        if not inspect(engine).has_table(Job.__tablename__):
            parser.error("Run alembic upgrade head on the workbench database first.")
    if args.regression:
        with Session(engine) as session:
            selected = dataset(session, "regression")
        if not selected:
            parser.error("Add an adjudicated correction to the regression set first.")
    else:
        selected = [available[key] for key in args.cases]
    try:
        report = compare_remote(selected, args.baseline, args.candidate)
        if args.save_to_workbench:
            from .remote_import import save_to_workbench

            print("Saved workbench comparison", save_to_workbench(engine, selected, report))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    run_cli(main)
