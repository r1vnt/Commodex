"""The release checker must not confuse a missing/rounded report with sign-off."""

import json

from tests.calendar_v1_gate import evaluate


def evidence(
    tmp_path,
    *,
    lines=2,
    branches=2,
    case='<testcase classname="tests.example" name="test_public_api"/>',
):
    source = tmp_path / "src/commodex/core/calendar"
    source.mkdir(parents=True)
    (source / "sample.py").write_text("value = 1\n", encoding="utf-8")
    junit = tmp_path / "tests.xml"
    junit.write_text(
        "<testsuites><testsuite>" + case + "</testsuite></testsuites>", encoding="utf-8"
    )
    coverage = tmp_path / "coverage.json"
    coverage.write_text(
        json.dumps(
            {
                "meta": {"branch_coverage": True},
                "files": {
                    "src/commodex/core/calendar/sample.py": {
                        "summary": {
                            "covered_lines": lines,
                            "num_statements": 2,
                            "covered_branches": branches,
                            "num_branches": 2,
                        }
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    policy = {
        "schema_version": 1,
        "scope": "synthetic checker test",
        "criteria": [{"id": "public", "tests": ["tests/example.py::test_public_api"]}],
        "conventions": [],
    }
    return policy, junit, coverage


def test_signoff_requires_complete_line_and_branch_counts(tmp_path):
    policy, junit, coverage = evidence(tmp_path, branches=1)
    assert evaluate(tmp_path, policy, junit, coverage)["status"] == "open"
    report = json.loads(coverage.read_text())
    report["files"]["src/commodex/core/calendar/sample.py"]["summary"][
        "covered_branches"
    ] = 2
    coverage.write_text(json.dumps(report))
    assert evaluate(tmp_path, policy, junit, coverage)["status"] == "complete"


def test_signoff_rejects_skipped_missing_and_unmeasured_evidence(tmp_path):
    policy, junit, coverage = evidence(
        tmp_path,
        case='<testcase classname="tests.example" name="test_public_api"><skipped/></testcase>',
    )
    assert evaluate(tmp_path, policy, junit, coverage)["status"] == "open"
    junit.write_text("<testsuites><testsuite/></testsuites>")
    assert evaluate(tmp_path, policy, junit, coverage)["status"] == "open"
    junit.write_text(
        '<testsuites><testsuite><testcase classname="tests.example" name="test_public_api"/></testsuite></testsuites>'
    )
    (tmp_path / "src/commodex/core/calendar/unmeasured.py").write_text("value = 2\n")
    assert evaluate(tmp_path, policy, junit, coverage)["status"] == "open"


def test_zero_verified_market_data_does_not_block_software_release(tmp_path):
    policy, junit, coverage = evidence(tmp_path)
    policy["market_data"] = {
        "independently_verified_schedules": 0,
        "officially_verified_schedules": 0,
    }
    result = evaluate(tmp_path, policy, junit, coverage)
    assert result["status"] == result["engineering_status"] == "complete"
    assert result["market_data_status"] == "not_required"


def test_distributed_verification_claim_still_requires_evidence(tmp_path):
    policy, junit, coverage = evidence(tmp_path)
    policy["conventions"] = [
        {
            "id": "CLAIM",
            "classification": "production",
            "distributed": True,
            "documented_example": "tests/example.py::test_public_api",
        }
    ]
    result = evaluate(tmp_path, policy, junit, coverage)
    assert result["engineering_status"] == "complete"
    assert result["status"] == "open" and result["market_data_failures"]
