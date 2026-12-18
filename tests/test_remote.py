"""Exercise real SDK tracing and evaluation locally with network I/O disabled."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import langsmith as ls
import pytest
from langsmith.schemas import Example
from langsmith.utils import LangSmithNotFoundError
from sqlalchemy import select
from sqlalchemy.orm import Session

import eval_smoke
import trace_smoke
from invoice_eval import remote, reviews, storage
from invoice_eval.experiments import comparison, process_one
from invoice_eval.fixtures import load_cases
from invoice_eval.remote_import import save_to_workbench


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setenv("LANGSMITH_PROJECT", "test")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    monkeypatch.delenv("LANGSMITH_RUNS_ENDPOINTS", raising=False)
    monkeypatch.delenv("LANGCHAIN_RUNS_ENDPOINTS", raising=False)
    requests = Mock(side_effect=AssertionError("SDK network calls are disabled"))
    monkeypatch.setattr(ls.Client, "request_with_retries", requests)
    client = ls.Client(
        auto_batch_tracing=False,
        api_url="http://localhost:1",
        api_key="test",
        info={"version": "0.18"},
    )
    yield client
    requests.assert_not_called()


def test_explicit_opt_in(offline, monkeypatch):
    assert not remote.enabled()
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    with pytest.raises(RuntimeError, match="opt in"):
        remote.configured_client()
    monkeypatch.setenv("LANGSMITH_API_KEY", "test")
    assert remote.enabled()
    monkeypatch.setenv("LANGSMITH_RUNS_ENDPOINTS", "[]")
    assert not remote.enabled()


def test_destination_tracks_workspace_and_project(offline, monkeypatch):
    monkeypatch.delenv("LANGSMITH_WORKSPACE_ID", raising=False)
    monkeypatch.delenv("LANGSMITH_ENDPOINT", raising=False)
    assert remote.destination() is None
    assert not remote.matches_destination({})
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "first-test-key")
    single = {"trace_destination": remote.destination()}
    assert remote.matches_destination(single)
    assert "first-test-key" not in str(single)
    monkeypatch.setenv("LANGSMITH_API_KEY", "other-test-key")
    assert not remote.matches_destination(single)
    monkeypatch.setenv("LANGSMITH_WORKSPACE_ID", "workspace-1")
    fixed = {"trace_destination": remote.destination()}
    monkeypatch.setenv("LANGSMITH_API_KEY", "rotated-test-key")
    assert remote.matches_destination(fixed)
    for name in ("LANGSMITH_ENDPOINT", "LANGSMITH_PROJECT", "LANGSMITH_WORKSPACE_ID"):
        with monkeypatch.context() as changed:
            changed.setenv(name, "different")
            assert not remote.matches_destination(fixed)


def test_traced_root_and_child_have_no_reference_data(offline, monkeypatch):
    creates = Mock()
    updates = Mock()
    monkeypatch.setattr(ls.Client, "create_run", creates)
    monkeypatch.setattr(ls.Client, "update_run", updates)
    monkeypatch.setattr(remote, "configured_client", lambda: offline)
    run_id = str(ls.uuid7())
    result = remote.run_traced(load_cases()[1].snapshot, "baseline", run_id)
    starts = {call.kwargs["name"]: call.kwargs for call in creates.call_args_list}
    ends = {call.kwargs["name"]: call.kwargs["outputs"] for call in updates.call_args_list}
    root = starts["investigate_invoice"]
    assert str(root["id"]) == run_id
    assert set(root["inputs"]) == {"case_id", "revision", "note", "snapshot_hash"}
    assert starts["list_receipts"]["parent_run_id"] == root["id"]
    assert starts["list_receipts"]["run_type"] == "tool"
    assert [r["id"] for r in ends["list_receipts"]["records"]] == ["GR-01"]
    assert ends["investigate_invoice"]["proposal"]["route"] == result.proposal.route == "hold"


def test_smoke_feedback_links_to_root_after_flush(offline, monkeypatch):
    calls = Mock()
    monkeypatch.setattr(ls.Client, "create_run", calls.create_run)
    monkeypatch.setattr(ls.Client, "update_run", calls.update_run)
    monkeypatch.setattr(ls.Client, "flush", calls.flush)
    monkeypatch.setattr(trace_smoke, "configured_client", lambda: offline)
    monkeypatch.setattr(trace_smoke, "send_feedback", calls.feedback)
    trace_smoke.main()
    root, child = [call.kwargs for call in calls.create_run.call_args_list]
    assert child["name"] == "list_receipts" and child["parent_run_id"] == root["id"]
    assert calls.update_run.call_args_list[0].kwargs["outputs"]["records"] == [["GR-01", 80]]
    assert calls.feedback.call_args.args[1] == str(root["id"])
    assert [call[0] for call in calls.mock_calls[-2:]] == ["flush", "feedback"]


def test_feedback_created_and_read_back_with_project():
    client = Mock(spec=ls.Client)
    target, key = str(ls.uuid7()), str(ls.uuid7())
    payload = {"key": "reviewer_agrees", "score": 1, "comment": "Matches"}
    client.read_feedback.side_effect = [
        LangSmithNotFoundError("missing"),
        SimpleNamespace(run_id=target, **payload),
    ]
    remote.send_feedback(key, target, payload, client=client, session_id="project")
    assert client.read_feedback.call_count == 2
    assert client.create_feedback.call_args.kwargs["session_id"] == "project"


def test_feedback_uncertain_delivery_reconciles_before_retry():
    client = Mock(spec=ls.Client)
    target, key = str(ls.uuid7()), str(ls.uuid7())
    payload = {"key": "reviewer_agrees", "score": 0, "comment": "GR-02"}
    feedback = SimpleNamespace(run_id=target, **payload)
    client.read_feedback.side_effect = [LangSmithNotFoundError("missing"), feedback]
    client.create_feedback.side_effect = TimeoutError()
    with pytest.raises(TimeoutError):
        remote.send_feedback(key, target, payload, client=client, session_id="project")
    remote.send_feedback(key, target, payload, client=client, session_id="project")
    client.create_feedback.assert_called_once_with(
        feedback_id=key, run_id=target, session_id="project", stop_after_attempt=1, **payload
    )


def test_feedback_lookup_error_or_collision_never_sends():
    client = Mock(spec=ls.Client)
    client.read_feedback.side_effect = [TimeoutError(), SimpleNamespace(run_id="wrong")]
    for error in (TimeoutError, ValueError):
        with pytest.raises(error):
            remote.send_feedback("stable", "target", {}, client=client)
    client.create_feedback.assert_not_called()


def test_changed_dataset_aborts_without_writes():
    client = Mock(spec=ls.Client)
    wanted = {"metadata": {"case_id": "B"}, "inputs": {}, "outputs": {"route": "clear_check"}}
    wrong = SimpleNamespace(**{**wanted, "outputs": {"route": "hold"}})
    for rows in ([wrong], [wrong, wrong], []):
        client.list_examples.return_value = rows
        with pytest.raises(ValueError, match="differs"):
            remote._frozen_dataset(client, "test", [wanted])
    client.create_examples.assert_not_called()


@pytest.fixture
def local_experiment(offline, monkeypatch):
    """Use the SDK's local evaluator and stand in for its hosted dataset and project IDs."""
    monkeypatch.setattr(Path, "write_text", Mock())
    client = Mock(spec=ls.Client)
    client.has_dataset.return_value = False
    client.create_dataset.return_value = SimpleNamespace(id=ls.uuid7())

    def create_examples(*, dataset_id, examples):
        client.list_examples.return_value = [
            Example(dataset_id=dataset_id, id=ls.uuid7(), **ex) for ex in reversed(examples)
        ]

    class Results(list):
        url = None

    def evaluate(target, **options):
        rows = Results(offline.evaluate(target, upload_runs=False, **options))
        rows.experiment_id = ls.uuid7()
        return rows

    client.create_examples.side_effect = create_examples
    client.evaluate.side_effect = evaluate
    monkeypatch.setattr(remote, "configured_client", lambda: client)
    return client


@pytest.mark.filterwarnings("ignore:.*upload_runs.*beta")
def test_smoke_experiments_reproduce_all_three_failures(local_experiment):
    report = eval_smoke.main()
    assert json.loads(Path.write_text.call_args.args[0]) == report
    for name, experiment in report["experiments"].items():
        rows = experiment["rows"]
        assert all(rows["A"]["scores"].values())
        assert list(rows["B"]["scores"].values()) == [name == "candidate"] * 3
        assert rows["A"]["run_id"] != rows["B"]["run_id"]


@pytest.mark.filterwarnings("ignore:.*upload_runs.*beta")
def test_product_experiments_keep_labels_out_of_target_inputs(local_experiment):
    report = remote.compare_remote(load_cases()[:2], "baseline", "candidate")
    for example in local_experiment.list_examples.return_value:
        assert set(example.inputs) == {"case_id", "revision", "note", "snapshot_hash"}
        assert "route" in example.outputs
    experiments = report["experiments"]
    assert not experiments["baseline"]["rows"]["B"]["scores"]["proposal"]
    assert experiments["candidate"]["rows"]["B"]["scores"]["proposal"]


def test_invalid_remote_requests_fail_before_dataset_creation(local_experiment):
    cases = load_cases()
    with pytest.raises(ValueError, match="six"):
        remote.compare_remote(cases[:7], "rules", "live")
    with pytest.raises(ValueError, match="holdout"):
        remote.compare_remote([next(c for c in cases if c.split == "holdout")], "rules", "candidate")
    with pytest.raises(ValueError, match="distinct case IDs"):
        remote.compare_remote([cases[0], cases[0]], "rules", "candidate")
    local_experiment.create_dataset.assert_not_called()


def test_experiment_link_uses_its_own_session(monkeypatch):
    client = Mock()
    client.runs.get_url = AsyncMock(return_value=SimpleNamespace(url="https://example.test/run"))
    monkeypatch.setattr(remote, "configured_client", lambda: client)
    monkeypatch.setattr(remote, "enabled", lambda: True)
    assert remote.trace_url("root", "experiment") == "https://example.test/run"
    client.runs.get_url.assert_awaited_once_with("root", project_id="experiment", trace_id="root")
    client.read_project.assert_not_called()


@pytest.mark.filterwarnings("ignore:.*upload_runs.*beta")
def test_cli_preserves_sdk_run_ids_scores_and_outputs(local_experiment, monkeypatch):
    monkeypatch.setattr(remote, "destination", lambda: "synthetic-destination")
    engine = storage.connect("sqlite:///:memory:")
    storage.Base.metadata.create_all(engine)
    monkeypatch.setattr(storage, "connect", lambda: engine)
    monkeypatch.setattr(sys, "argv", ["remote", "--cases", "A", "B", "--save-to-workbench"])
    remote.main()
    report = json.loads(Path.write_text.call_args.args[0])
    token = save_to_workbench(engine, load_cases()[:2], report)
    assert not process_one(engine)
    with Session(engine) as session:
        job = session.scalars(select(storage.Job)).one()
        assert job.id == token and job.state == "done"
        assert job.remote_ids["dataset_id"] == report["dataset_id"]
        assert len(session.scalars(select(storage.Run)).all()) == 4
        a, b = comparison(session, job)
        assert a.change("all") == "Still correct" and b.change("all") == "Improved"
        for side in (b.left, b.right):
            run = side.run
            exp = report["experiments"][run.version]
            source = exp["rows"]["B"]
            assert (
                run.versions["experiment_id"]
                == exp["id"]
                == job.remote_ids["experiments"][run.version]
            )
            assert run.remote_id == source["run_id"] and run.result == source["outputs"]
            assert side.scores == source["scores"] and run.elapsed_ms is not None
    reviews.submit(
        engine,
        token=storage.uid(),
        run_id=b.left.run.id,
        snapshot_id=b.left.run.snapshot_id,
        revision=0,
        reviewer="test",
        action="correct",
        answer=b.expected,
    )
    sender = Mock()
    assert reviews.sync_one(engine, sender)
    assert sender.call_args.args[1] == b.left.run.remote_id
    assert sender.call_args.kwargs == {"session_id": report["experiments"]["baseline"]["id"]}
    engine.dispose()


@pytest.mark.filterwarnings("ignore:.*upload_runs.*beta")
def test_numeric_sdk_scores_are_saved_as_verified_booleans(local_experiment):
    engine = storage.connect("sqlite:///:memory:")
    storage.Base.metadata.create_all(engine)
    cases = load_cases()[:2]
    report = remote.compare_remote(cases, "baseline", "candidate")
    for experiment in report["experiments"].values():
        for row in experiment["rows"].values():
            row["scores"] = {k: float(v) for k, v in row["scores"].items()}
    job_id = save_to_workbench(engine, cases, report)
    with Session(engine) as session:
        a, b = comparison(session, session.get(storage.Job, job_id))
        assert a.change("all") == "Still correct"
        assert b.change("all") == "Improved"
        assert b.right.passed("proposal") is True
        assert b.left.passed("proposal") is False
    engine.dispose()


@pytest.mark.filterwarnings("ignore:.*upload_runs.*beta")
def test_mismatched_sdk_example_rolls_back_the_pair(local_experiment):
    engine = storage.connect("sqlite:///:memory:")
    storage.Base.metadata.create_all(engine)
    cases = load_cases()[:2]
    report = remote.compare_remote(cases, "baseline", "candidate")
    report["experiments"]["candidate"]["rows"]["B"]["example_id"] = "wrong"
    with pytest.raises(ValueError, match="inconsistent"):
        save_to_workbench(engine, cases, report)
    with Session(engine) as session:
        for model in (storage.Job, storage.Run, storage.Attempt, storage.Document):
            assert session.scalar(select(model)) is None
    engine.dispose()
