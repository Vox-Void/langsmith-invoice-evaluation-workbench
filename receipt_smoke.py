"""Two hand-labelled receipts. Run directly with Python, no dependencies needed."""

from copy import deepcopy

CASES = [
    {
        "id": "A",
        "inputs": {"invoice_qty": 100, "receipts": [["GR-01", 80]]},
        "expected": {"route": "hold", "received": 80, "ids": ["GR-01"]},
    },
    {
        "id": "B",
        "inputs": {"invoice_qty": 100, "receipts": [["GR-01", 80], ["GR-02", 20]]},
        "expected": {"route": "clear_check", "received": 100, "ids": ["GR-01", "GR-02"]},
    },
]


def decide(invoice_qty, receipts):
    received = sum(quantity for _, quantity in receipts)
    if received < invoice_qty:
        route = "hold"
    elif received == invoice_qty:
        route = "clear_check"
    else:
        route = "manual_review"
    return {"route": route, "received": received, "ids": sorted(key for key, _ in receipts)}


def baseline(inputs):
    return decide(inputs["invoice_qty"], inputs["receipts"][:1])


def candidate(inputs):
    return decide(inputs["invoice_qty"], inputs["receipts"])


def compare():
    results = {}
    for version in (baseline, candidate):
        passed = 0
        for case in CASES:
            actual = version(deepcopy(case["inputs"]))
            correct = actual == case["expected"]
            passed += int(correct)
            print(version.__name__, case["id"], actual, "PASS" if correct else "FAIL")
        results[version.__name__] = passed
    return results


if __name__ == "__main__":
    results = compare()
    if results != {"baseline": 1, "candidate": 2}:
        raise SystemExit(f"Unexpected result: {results}")
    print("Passed cases:", results)
