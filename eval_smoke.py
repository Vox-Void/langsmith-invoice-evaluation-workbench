"""Compare two deterministic receipt functions in an opted-in LangSmith workspace."""

from invoice_eval.remote import experiments, run_cli
from receipt_smoke import CASES, baseline, candidate


def receipt_metrics(outputs, reference_outputs):
    return [
        {"key": "route_correct", "score": outputs["route"] == reference_outputs["route"]},
        {
            "key": "evidence_correct",
            "score": sorted(outputs["ids"]) == sorted(reference_outputs["ids"]),
        },
        {"key": "quantity_correct", "score": outputs["received"] == reference_outputs["received"]},
    ]


def main():
    records = [
        {"inputs": row["inputs"], "outputs": row["expected"], "metadata": {"case_id": row["id"]}}
        for row in CASES
    ]
    targets = [
        (target, {"implementation": target.__name__, "fixture_revision": "v1"})
        for target in (baseline, candidate)
    ]
    report = experiments("ap-receipt-pair-v1", records, targets, receipt_metrics)
    for version, experiment in report["experiments"].items():
        for key, row in experiment["rows"].items():
            print(version, key, row["scores"])
    return report


if __name__ == "__main__":
    run_cli(main)
