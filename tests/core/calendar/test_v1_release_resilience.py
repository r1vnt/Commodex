"""Explicit expensive gates: actual isolated source mutations and large batches."""

import json
import os
import shutil
import subprocess
import sys
import time
import tracemalloc
import xml.etree.ElementTree as ET
from datetime import date, timedelta

import pytest


@pytest.mark.mutation
def test_calendar_targeted_source_mutants_are_killed(tmp_path, repository_root):
    """Three seeded source mutations; not a whole-package mutation score."""
    mutants = (
        (
            "prompt_boundary",
            "periods/resolution.py",
            "context.reference_timestamp < c.last_trade_at",
            "context.reference_timestamp <= c.last_trade_at",
            "test_listed_m1_and_m2_roll_at_the_explicit_last_trade_boundary",
        ),
        (
            "duration_factor",
            "physical/common.py",
            "3600000000",
            "360000000",
            "test_physical_delivery_hour_factor",
        ),
        (
            "publication_boundary",
            "reference.py",
            "elif publication > cutoff:",
            "elif publication >= cutoff:",
            "test_reference_notice_is_available_at_publication_not_one_tick_later",
        ),
    )
    results = []
    for name, source, old, new, oracle in mutants:
        target = tmp_path / name
        shutil.copytree(
            repository_root / "src",
            target / "src",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        test_file = target / "test_v1_workflows.py"
        shutil.copy2(
            repository_root / "tests/core/calendar/test_v1_workflows.py", test_file
        )
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(target / "src")

        def run(
            label,
            *,
            target=target,
            test_file=test_file,
            oracle=oracle,
            environment=environment,
        ):
            junit = target / (label + ".xml")
            code = "import commodex.core.calendar as c; from pathlib import Path; assert Path(c.__file__).is_relative_to(Path(__import__('sys').argv[1])); import pytest; raise SystemExit(pytest.main(__import__('sys').argv[2:]))"
            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    code,
                    str(target),
                    "-q",
                    "--noconftest",
                    "--import-mode=importlib",
                    str(test_file) + "::" + oracle,
                    "--junitxml=" + str(junit),
                ],
                cwd=target,
                env=environment,
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )
            assert junit.exists(), result.stdout + result.stderr
            cases = ET.parse(junit).getroot().findall(".//testcase")
            assert cases and not any(
                c.find("error") is not None or c.find("skipped") is not None
                for c in cases
            ), result.stdout + result.stderr
            return result, sum(c.find("failure") is not None for c in cases)

        baseline, failures = run("baseline")
        assert baseline.returncode == 0 and failures == 0, (
            baseline.stdout + baseline.stderr
        )
        source_file = target / "src/commodex/core/calendar" / source
        source_text = source_file.read_text(encoding="utf-8")
        assert old in source_text, (
            "Mutation target changed; review the oracle instead of silently skipping."
        )
        source_file.write_text(source_text.replace(old, new, 1), encoding="utf-8")
        mutant, failures = run("mutant")
        results.append(
            {
                "name": name,
                "killed": mutant.returncode == 1 and failures > 0,
                "failures": failures,
            }
        )
    (repository_root / "artifacts").mkdir(parents=True, exist_ok=True)
    (repository_root / "artifacts/calendar-mutation.json").write_text(
        json.dumps(
            {"scope": "three seeded Calendar source mutants", "results": results},
            indent=2,
        ),
        encoding="utf-8",
    )
    assert all(r["killed"] for r in results), results


@pytest.mark.performance
def test_million_observation_calendar_stream_is_exact_and_chunked(repository_root):
    """Record time and memory at 10k/100k/1m without claiming an unmeasured SLA."""
    from commodex.core.calendar.batch import iter_batches
    from commodex.core.calendar.business_days import is_business_day

    rows = []
    for size in (10000, 100000, 1000000):
        values = (date(2027, 1, 4) + timedelta(days=i % 7) for i in range(size))
        tracemalloc.start()
        start = time.perf_counter()
        opened = 0
        seen = 0
        for batch in iter_batches(is_business_day, values, chunk_size=4096):
            assert not batch.errors and not batch.missing
            assert len(batch.values) <= 4096
            seen += len(batch.values)
            opened += sum(batch.values)
        elapsed = time.perf_counter() - start
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert seen == size and opened == (size // 7) * 5 + min(size % 7, 5)
        rows.append(
            {
                "observations": size,
                "seconds": elapsed,
                "peak_traced_bytes": peak,
                "chunk_size": 4096,
            }
        )
    (repository_root / "artifacts").mkdir(parents=True, exist_ok=True)
    (repository_root / "artifacts/calendar-performance.json").write_text(
        json.dumps({"measurements": rows, "absolute_sla_claimed": False}, indent=2),
        encoding="utf-8",
    )


@pytest.mark.performance
def test_eight_roadmap_benchmark_categories_cold_and_warm(repository_root):
    """Record cold and warm timings across all 8 benchmark categories requested in §15.2."""
    from datetime import UTC, datetime

    from commodex.core import calendar as cal
    from commodex.core.calendar import batch
    from commodex.core.calendar import contract_dates as lifecycle
    from commodex.core.calendar.business_days import BusinessDayCalendar
    from commodex.core.calendar.cache import CacheKey, ScheduleCache
    from commodex.core.calendar.contract_cycles import (
        generate_contract_months,
        get_contract_cycle,
    )
    from commodex.core.calendar.expiry_rules import (
        ExpiryRuleRegistry,
        build_product_rule_template,
        product_rule_context,
    )
    from commodex.core.calendar.registry import CalendarRegistry
    from commodex.core.calendar.serialisation import dumps, loads
    from commodex.core.calendar.types import (
        CalendarDefinition,
        CalendarProvenance,
        DateRange,
        UTCTimestamp,
        WeekMask,
        YearMonth,
    )

    known = UTCTimestamp(datetime(2026, 12, 1, tzinfo=UTC))
    bday = BusinessDayCalendar()
    cycle = get_contract_cycle("CBOT.CORN.ZC")
    reg = CalendarRegistry()
    defn = CalendarDefinition(
        "PERF.CAL",
        "Perf",
        "business",
        "UTC",
        WeekMask.MON_FRI,
        (),
        (),
        (),
        date(2025, 1, 1),
        None,
        "1",
        CalendarProvenance("Synthetic", published_at=known, status="confirmed"),
    )
    reg.register_calendar(defn, published_at=known)

    brent_tpl = build_product_rule_template(
        "ice_brent",
        product_id="ICE.PERF",
        calendar_id="PERF.CAL",
        published_at=known,
        recorded_at=known,
    )
    brent_ref = lifecycle.ContractReference(
        "ICE.PERF.H27", "ICE.PERF", YearMonth(2027, 3)
    )
    exp_reg = ExpiryRuleRegistry()
    exp_reg.register_many(
        rules=brent_tpl.rules,
        definitions=(brent_tpl.definition,),
        contracts=(brent_ref,),
    )
    exp_ctx = lifecycle.LifecycleContext(
        calendars={"PERF.CAL": defn}, rule_context=product_rule_context()
    )

    def bench(name, fn):
        t0 = time.perf_counter()
        fn()
        cold = time.perf_counter() - t0
        t1 = time.perf_counter()
        for _ in range(5):
            fn()
        warm = (time.perf_counter() - t1) / 5
        return {"category": name, "cold_seconds": cold, "warm_seconds": warm}

    cache_obj = ScheduleCache(max_entries=128)
    cache_key = CacheKey(
        "PERF.CAL",
        "1",
        "iana",
        DateRange(date(2027, 1, 4), date(2027, 1, 5)),
        "strict",
        known.value,
        "a" * 64,
    )
    period = cal.parse_period(
        "Q1-2027", convention="UK_POWER", reference_timestamp=known, as_of=known
    )
    batch_dates = [date(2027, 1, 4) + timedelta(days=i % 7) for i in range(1000)]

    report = [
        bench("business_day", lambda: bday.is_business_day(date(2027, 1, 4))),
        bench(
            "expiry",
            lambda: lifecycle.get_contract_lifecycle(
                brent_ref, registry=exp_reg, context=exp_ctx, as_of=known, strict=False
            ),
        ),
        bench(
            "prompt_generation",
            lambda: generate_contract_months(cycle, count=120, start=date(2027, 1, 1)),
        ),
        bench(
            "delivery_generation",
            lambda: cal.delivery_schedule(period, product="BASELOAD"),
        ),
        bench("batch", lambda: batch.is_business_day_batch(batch_dates, bday)),
        bench(
            "registry",
            lambda: reg.resolve_calendar(
                "PERF.CAL", on_date=date(2027, 1, 4), as_of=known
            ),
        ),
        bench(
            "cache",
            lambda: cache_obj.get_or_compute(
                cache_key, lambda: bday.is_business_day(date(2027, 1, 4))
            ),
        ),
        bench("serialisation", lambda: loads(dumps(defn))),
    ]
    (repository_root / "artifacts").mkdir(parents=True, exist_ok=True)
    (repository_root / "artifacts/calendar-benchmarks-matrix.json").write_text(
        json.dumps({"categories": report, "absolute_sla_claimed": False}, indent=2),
        encoding="utf-8",
    )
    assert len(report) == 8
