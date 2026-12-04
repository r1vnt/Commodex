"""Static, dependency, four-tier API surface, and release-evidence checks."""
from pathlib import Path
import json
import subprocess
import sys
import pytest


def test_all_sources_compile(repository_root):
    for root in (repository_root / "src/commodex", repository_root / "tests"):
        for path in root.rglob("*.py"):
            compile(path.read_text(encoding="utf-8"), str(path), "exec")
    from tests.core.units._test_layout import check

    check(repository_root)


def test_critical_lint_rules_for_imports_names_syntax_and_control_flow(repository_root):
    pytest.importorskip("ruff", reason="Install commodex[dev] for the static lint gate")
    result = subprocess.run(
        [sys.executable, "-B", "-m", "ruff", "check", "src/commodex", "tests", "--select", "E9,F63,F7,F82", "--output-format", "concise"],
        cwd=repository_root,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_numeric_and_storage_boundary_type_checks(repository_root):
    pytest.importorskip("mypy", reason="Install commodex[dev] for gradual boundary type checks")
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "mypy",
            "--follow-imports=skip",
            "--ignore-missing-imports",
            "--cache-dir",
            str(repository_root / "artifacts/mypy-cache"),
            "src/commodex/core/units/precision.py",
            "src/commodex/core/units/batch.py",
            "src/commodex/core/units/serialisation.py",
        ],
        cwd=repository_root,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_high_confidence_dead_and_unreachable_code_detection(repository_root):
    pytest.importorskip("vulture", reason="Install the dev vulture tool for high-confidence dead-code analysis")
    from tests.core.units._test_layout import expected_files

    result = subprocess.run(
        [sys.executable, "-B", "-m", "vulture", *("src/commodex/core/units/" + path for path in expected_files()), "--min-confidence", "100"],
        cwd=repository_root,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_cyclomatic_complexity_analysis_records_real_function_metrics(repository_root):
    pytest.importorskip("radon", reason="Install the dev radon tool for cyclomatic-complexity reporting")
    from tests.core.units._test_layout import expected_files

    result = subprocess.run(
        [sys.executable, "-B", "-m", "radon", "cc", *("src/commodex/core/units/" + path for path in expected_files()), "-j"],
        cwd=repository_root,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    values = json.loads(result.stdout)
    functions = [item for entries in values.values() for item in entries]
    assert functions and all(item["complexity"] >= 1 for item in functions)
    (repository_root / "artifacts/complexity.json").write_text(json.dumps(values, indent=2) + "\n", encoding="utf-8")


def test_public_api_tiers_and_semantic_path_coverage_are_declared(repository_root):
    import commodex.core.units as core_units
    import commodex.units as units
    from commodex.units import advanced, experimental

    assert units.__all__ == core_units.__all__
    assert len(units.__all__) == len(set(units.__all__))
    assert 60 <= len(units.__all__) <= 120
    assert units.INTERFACE_LEVEL == "public"
    assert advanced.INTERFACE_LEVEL == "advanced"
    assert experimental.INTERFACE_LEVEL == "experimental"
    assert units.INTERFACE_TIERS == ("public", "advanced", "experimental", "internal")

    pub_set = set(units.__all__)
    adv_set = set(advanced.__all__)
    exp_set = set(experimental.__all__)
    assert not (pub_set & adv_set)
    assert not (pub_set & exp_set)
    assert not (adv_set & exp_set)
    assert not any(name.startswith("_") for name in (pub_set | adv_set | exp_set))
    assert all(name in vars(core_units) for name in units.__all__)
    assert all(name in vars(advanced) for name in advanced.__all__)
    assert all(name in vars(experimental) for name in experimental.__all__)

    from tests.core.units._test_layout import expected_files

    base = repository_root / "tests/core/units"
    missing = []
    for path in expected_files():
        if path.endswith("__init__.py"):
            continue
        source = Path(path)
        target = base / source.parent / ("test_" + source.name)
        if not target.is_file():
            missing.append(target.relative_to(repository_root).as_posix())
    assert not missing, missing


@pytest.mark.network_audit
def test_pinned_dependency_vulnerability_audit(repository_root, tmp_path):
    pytest.importorskip("pip_audit", reason="Install commodex[dev] for dependency advisory auditing")
    import tomllib

    packages = tomllib.loads((repository_root / "pylock.toml").read_text(encoding="utf-8"))["packages"]
    requirements = tmp_path / "locked-requirements.txt"
    requirements.write_text("\n".join(item["name"] + "==" + item["version"] for item in packages if "version" in item) + "\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pip_audit", "--no-deps", "--disable-pip", "-r", str(requirements), "--format", "json"],
        cwd=repository_root,
        capture_output=True,
        text=True,
        timeout=180,
    )
    (repository_root / "artifacts/dependency-audit.json").write_text(result.stdout, encoding="utf-8")
    assert result.returncode == 0, result.stdout + result.stderr
