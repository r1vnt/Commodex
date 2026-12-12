"""Fail-closed Calendar v1 sign-off from actual JUnit and branch-coverage evidence.

python -m tests.calendar_v1_gate --junit artifacts/calendar-tests.xml \
    --coverage artifacts/calendar-coverage.json --output artifacts/calendar-v1-signoff.json
Only a successful evidence evaluation writes status='complete'. It never changes
library versions or claims that research fixtures certify a whole market.
"""

from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import xml.etree.ElementTree as ET


def evaluate(root, policy, junit, coverage, *, market_data=False):
    if policy.get("schema_version") != 1:
        raise ValueError("Unknown Calendar sign-off policy schema.")
    failures = []
    criteria = []
    cases = ET.parse(junit).getroot().findall(".//testcase")

    def matching_cases(selector):
        file, *parts = selector.split("::")
        classname = ".".join([file.removesuffix(".py").replace("/", "."), *parts[:-1]])
        return [
            case
            for case in cases
            if case.get("classname") == classname
            and case.get("name", "").split("[")[0] == parts[-1]
        ]

    for criterion in policy["criteria"]:
        missing = []
        bad = []
        for selector in criterion["tests"]:
            matching = matching_cases(selector)
            if not matching:
                missing.append(selector)
            for case in matching:
                if any(
                    case.find(tag) is not None
                    for tag in ("failure", "error", "skipped")
                ):
                    bad.append(selector + ":" + case.get("name", ""))
        passed = not missing and not bad
        criteria.append(
            {
                "id": criterion["id"],
                "passed": passed,
                "missing_tests": missing,
                "failed_or_skipped": bad,
            }
        )
        if not passed:
            failures.append("Acceptance evidence incomplete: " + criterion["id"])
    if any(
        case.find(tag) is not None for case in cases for tag in ("failure", "error")
    ):
        failures.append("The Calendar test run contains failures/errors.")
    report = json.loads(Path(coverage).read_text(encoding="utf-8"))
    if report.get("meta", {}).get("branch_coverage") is not True:
        failures.append("Calendar branch coverage was not measured.")
    prefix = "src/commodex/core/calendar/"
    measured = {}
    for filename, row in report.get("files", {}).items():
        name = filename.replace("\\", "/")
        index = name.find(prefix)
        if index >= 0:
            measured[name[index:]] = row
    source_files = {
        p.relative_to(root).as_posix() for p in (root / prefix).rglob("*.py")
    }
    for missing in sorted(source_files - set(measured)):
        failures.append("Calendar source missing from coverage: " + missing)
    totals = {
        "covered_lines": 0,
        "num_statements": 0,
        "covered_branches": 0,
        "num_branches": 0,
        "excluded_lines": 0,
    }
    for filename, row in measured.items():
        summary = row["summary"]
        for key in (
            "covered_lines",
            "num_statements",
            "covered_branches",
            "num_branches",
        ):
            value = summary[key]
            if type(value) is not int or value < 0:
                raise ValueError("Invalid coverage counts.")
            totals[key] += value
        totals["excluded_lines"] += summary.get("excluded_lines", 0)
        if (
            summary["covered_lines"] != summary["num_statements"]
            or summary["covered_branches"] != summary["num_branches"]
        ):
            failures.append("Calendar coverage is below 100%: " + filename)
    if totals["num_statements"] == 0 or totals["num_branches"] == 0:
        failures.append("Calendar coverage contains no executable/branch evidence.")
    engineering_failures = list(failures)
    data_failures = []
    for convention in policy["conventions"]:
        if not convention.get("documented_example"):
            failures.append("Missing convention example: " + convention["id"])
        else:
            examples = matching_cases(convention["documented_example"])
            if not examples or any(
                case.find(tag) is not None
                for case in examples
                for tag in ("failure", "error", "skipped")
            ):
                failures.append(
                    "Convention example has not passed: " + convention["id"]
                )
        if convention["classification"] not in ("production", "research"):
            raise ValueError("Unknown release convention classification.")
        evidence = convention.get("source_fixture")
        if convention["classification"] == "production" and (
            market_data or convention.get("distributed", True)
        ):
            if not evidence:
                data_failures.append("Missing independent fixture: " + convention["id"])
            else:
                fixture = json.loads((root / evidence).read_text(encoding="utf-8"))
                if (
                    not fixture.get("independent_expected_values")
                    or not fixture.get("source", {}).get("url")
                    or not fixture.get("cases")
                    or fixture.get("verification_status")
                    not in (
                        "source_checked",
                        "independently_verified",
                        "official_reference_verified",
                    )
                ):
                    data_failures.append(
                        "Incomplete independent source evidence: " + convention["id"]
                    )
    # Verified-data counts are informational. Only data actually distributed or
    # explicitly selected for a data release must substantiate its claims.
    engineering_failures.extend(
        failure for failure in failures if failure not in engineering_failures
    )
    failures.extend(data_failures)
    return {
        "schema_version": 1,
        "status": "open" if failures else "complete",
        "commit": os.environ.get("GITHUB_SHA"),
        "engineering_status": "open" if engineering_failures else "complete",
        "market_data_status": "open"
        if data_failures
        else "passed_claim_checks"
        if market_data
        else "not_required",
        "market_data_failures": data_failures,
        "criteria": criteria,
        "coverage": totals,
        "failures": failures,
        "scope": policy["scope"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--junit", required=True)
    parser.add_argument("--coverage", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--market-data",
        action="store_true",
        help="Also evaluate optional market-data release evidence.",
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        policy = json.loads(
            (root / "tests/calendar_v1_signoff.json").read_text(encoding="utf-8")
        )
        result = evaluate(
            root, policy, args.junit, args.coverage, market_data=args.market_data
        )
    except (OSError, ValueError, KeyError, TypeError, ET.ParseError) as exc:
        result = {
            "schema_version": 1,
            "status": "open",
            "commit": os.environ.get("GITHUB_SHA"),
            "failures": [str(exc)],
        }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print("Calendar v1: " + result["status"])
    for failure in result.get("failures", ()):
        print(failure)
    return 0 if result["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
