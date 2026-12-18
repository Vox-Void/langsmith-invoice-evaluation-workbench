"""Import a completed SDK comparison in one transaction. Never dispatch new runs."""

from datetime import datetime

from sqlalchemy.orm import Session

from .domain import Case, Investigation
from .evaluators import score
from .experiments import freeze
from .storage import Attempt, Job, Run, digest


def save_to_workbench(engine, cases: list[Case], report: dict) -> str:
    experiments = report["experiments"]
    ids = {version: experiment["id"] for version, experiment in experiments.items()}
    expected_ids = {case.snapshot.case_id for case in cases}
    if (
        len(experiments) != 2
        or len(set(ids.values())) != 2
        or not cases
        or len(expected_ids) != len(cases)
        or any(case.split == "holdout" for case in cases)
        or any(set(exp["rows"]) != expected_ids for exp in experiments.values())
    ):
        raise ValueError("Expected two complete experiments on the same unlocked cases.")
    baseline, candidate = experiments
    remote_ids = {"dataset_id": report["dataset_id"], "experiments": ids}
    token = "ls-" + digest(remote_ids)[:32]
    with Session(engine) as session, session.begin():
        if session.get(Job, token):
            return token
        manifest, attempts = [], []
        for case in cases:
            snapshot = case.snapshot
            key = freeze(session, snapshot)
            expected = case.expected.model_dump(mode="json")
            label_hash = digest(expected)
            manifest.append(
                {
                    "case_id": snapshot.case_id,
                    "snapshot_id": key,
                    "family": case.family,
                    "expected": expected,
                    "label_hash": label_hash,
                }
            )
            example_id = experiments[baseline]["rows"][snapshot.case_id]["example_id"]
            for version, experiment in experiments.items():
                row = experiment["rows"][snapshot.case_id]
                result = Investigation.model_validate(row["outputs"])
                verified = score(snapshot, case.expected, result)
                if (
                    row["failed"]
                    or result.error
                    or not row["finished"]
                    or row["example_id"] != example_id
                    or row["snapshot_hash"] != key
                    or row["label_hash"] != label_hash
                    or row["scores"] != verified
                ):
                    raise ValueError(f"Incomplete or inconsistent SDK result for {snapshot.case_id}.")
                started = datetime.fromisoformat(row["started"])
                finished = datetime.fromisoformat(row["finished"])
                run = Run(
                    snapshot_id=key,
                    version=version,
                    remote_id=row["run_id"],
                    versions={
                        **experiment["metadata"],
                        "experiment_id": experiment["id"],
                        "example_id": example_id,
                        "trace_destination": report.get("trace_destination"),
                    },
                    started=started,
                    finished=finished,
                    elapsed_ms=round((finished - started).total_seconds() * 1000),
                    result=row["outputs"],
                    status="done",
                )
                session.add(run)
                # Numeric SDK scores (1.0/0.0) can equal True/False. Store the
                # verified local booleans required by the comparison and replay.
                attempts.append((run, verified))
        session.add(
            Job(
                id=token,
                dataset=f"LangSmith · {report['dataset']}",
                remote_ids=remote_ids,
                created=datetime.fromisoformat(report["started"]),
                manifest=manifest,
                baseline=baseline,
                candidate=candidate,
                trials=1,
                state="done",
                versions={v: exp["metadata"] for v, exp in experiments.items()},
            )
        )
        session.flush()
        for run, scores in attempts:
            session.add(
                Attempt(
                    job_id=token,
                    run_id=run.id,
                    snapshot_id=run.snapshot_id,
                    version=run.version,
                    scores=scores,
                    state="done",
                    trial=1,
                )
            )
    return token
