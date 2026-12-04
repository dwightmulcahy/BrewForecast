"""Check independent backend line and branch percentages."""
import json
import sys
from pathlib import Path

MINIMUM = 91


def check(report):
    totals = report["totals"]
    if not report["meta"]["branch_coverage"]:
        raise ValueError("Branch coverage was not collected")
    results = {}
    for label, covered, total in (
        ("line", "covered_lines", "num_statements"),
        ("branch", "covered_branches", "num_branches"),
    ):
        count, population = totals[covered], totals[total]
        if not isinstance(count, int) or not isinstance(population, int) or not 0 <= count <= population or population == 0:
            raise ValueError(f"Invalid {label} coverage totals")
        percent = 100 * count / population
        results[label] = percent
        print(f"{label}: {count}/{population} ({percent:.2f}%), required {MINIMUM}%")
    return all(value >= MINIMUM for value in results.values())


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("Usage: check_coverage.py COVERAGE_JSON", file=sys.stderr)
        return 2
    try:
        return 0 if check(json.loads(Path(args[0]).read_text())) else 1
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Invalid coverage report: {type(error).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
