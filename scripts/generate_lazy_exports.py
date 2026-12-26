"""Generate lazy package-level exports for Commodex packages.

Each generated ``__init__.py`` maps every public name defined in the package's
modules to its defining module and loads it on first access (PEP 562), so the
package can be imported cheaply and without import cycles while
``from package import Name`` and IDE completion still work.

Usage::

    python scripts/generate_lazy_exports.py            # rewrite the configured packages
    python scripts/generate_lazy_exports.py --check    # exit 1 if any is out of date

A module's ``__all__`` is authoritative. Without one, its public names are its
top-level classes and functions, UPPER_CASE constants and CamelCase aliases
that it defines itself (imported names and ``TypeVar``s are skipped). When two
modules define the same name, the module listed first in ``PREFERRED`` wins
and the collision is reported in the generated file.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "commodex"

#: package path -> (docstring, preferred modules in collision order)
PACKAGES: dict[str, tuple[str, tuple[str, ...]]] = {
    "core/calendar/expiry": (
        "Declarative expiry rules composed from the shared calendar arithmetic engine.",
        ("rule_registry", "product_rules")),
    "core/calendar/lifecycle": (
        "Contractual obligations and scheduled lifecycle events, independent of roll decisions.",
        ("types", "enums", "event_graphs", "queries", "cutoff_times", "batch")),
    "core/calendar/periods": (
        "Shared temporal representation for pricing, delivery and fixing purposes.",
        ("types", "enums", "exceptions", "protocols", "policies", "arithmetic", "alignment",
         "decomposition", "resolution", "fixings", "quotational", "profiles", "registry", "batch")),
    "core/calendar/periods/weights": (
        "Contractual measures and normalisation, independent of forward-price modelling.", ("base",)),
    "core/calendar/rolling": (
        "Deterministic exposure-transfer plans; execution and financial models are external.",
        ("types", "enums", "exceptions", "protocols", "policies", "roll_windows", "roll_weights",
         "roll_states", "triggers", "eligibility", "contract_universe", "contract_selection", "deadlines",
         "constraints", "coverage", "exposure_mapping", "multi_contract", "multi_leg", "overrides",
         "roll_generation", "historical", "registry", "validation", "batch")),
    "core/calendar/rolling/observations": (
        "Point-in-time observations, independent of the future market-data package.", ("providers",)),
    "instruments/payoffs/profiles": (
        "Payoff profiles: a payoff's exact value across its drivers, and the shape that follows.",
        ("types", "grids", "builder", "analysis", "combination", "surface", "export")),
    "instruments/futures": (
        "Listed commodity futures: products, listed contracts, trades, holdings and strategies.",
        ("base", "types", "enums", "exceptions", "identifiers", "references", "metadata", "terms", "conventions",
         "classification", "requirements", "context", "protocols")),
    "instruments/futures/generation": (
        ("Public futures interface: contract requirements and lifecycle; holding settlements, cash flows, "
        "obligations, exposures and payoff."),
        ("api", "lifecycle", "observables", "payoffs", "cashflows", "obligations", "exposures")),
    "instruments/futures/market_data": (
        ("Futures pricing interfaces: separate price fields, declared curves, market-data requirements and "
        "valuation inputs."),
        ("prices", "requirements", "valuation")),
    "instruments/futures/adapters": (
        ("Futures record adapters: versioned external records (products, contracts, trades, clearing holdings, "
        "settlement prices and corrections, margin, tenders, assignments, cascade maps, continuous definitions) "
        "validated and converted offline, with provenance kept."),
        ("records", "product_definitions", "executions", "clearing_statements", "settlement_prices",
         "margin_records", "delivery_records")),
    "instruments/futures/results": (
        "Evaluated futures state: resolved contracts, settlement, margin and delivery results, and diagnostics.",
        ("resolved_future", "settlement_result", "delivery_result", "diagnostics")),
    "instruments/futures/contracts": (
        ("Contract variants: physical, cash-settled, average-price, differential, delivery-period, daily-prompt "
         "and size variants."),
        ("physical", "cash_settled", "average_price", "differential", "delivery_period", "daily_prompt",
         "size_variants")),
    "instruments/futures/listing": (
        "Listing: maturities, display symbols, specification versions, chains and fungibility.",
        ("maturities", "symbols", "series", "chain", "fungibility")),
    "instruments/futures/quotation": (
        "Quotation: contract economics (size, currency scale, multiplier) and daily price limits.",
        ("economics", "price_limits")),
    "instruments/futures/trading": (
        "Trading: fills and corrections, blocks, TAS and TAM, exchanges for related positions, spreads, give-ups.",
        ("executions", "blocks", "settlement_relative", "exchange_for_related", "spread_executions", "give_ups")),
    "instruments/futures/positions": (
        "Positions: append-only ledger, recalculated holdings, offsets, lots, transfers and position limits.",
        ("ledger", "holding", "offsets", "lots", "transfers", "limits")),
    "instruments/futures/settlement": (
        ("Settlement: versioned prices, the settlement chain, daily and intraday variation, corrections, final "
        "settlement and currency."),
        ("prices", "chain", "daily", "intraday", "corrections", "final", "currency")),
    "instruments/futures/margin": (
        "Margin records: supplied requirements, account balances by economic meaning, and margin calls.",
        ("requirements", "account", "calls")),
    "instruments/futures/expiry": (
        "Expiry: independent contract dates, deadlines, expiry outcomes and cascading.",
        ("dates", "deadlines", "outcomes", "cascading")),
    "instruments/futures/delivery": (
        ("Physical delivery: eligibility, tenders, assignment, adjustments, invoices, warrants, ratable delivery, "
        "alternatives, failures and the hand-off to Lifecycle and Cashflows."),
        ("eligibility", "tender", "assignment", "adjustments", "invoicing", "warrants", "period_delivery",
         "alternatives", "failures", "handoff")),
    "instruments/futures/rolling": (
        ("Position rolls: Calendar roll plans turned into linked closing and opening trades, their state and their "
        "costs."),
        ("position_rolls", "executions", "costs")),
    "instruments/futures/continuous": (
        ("Continuous price series: analytical constructions joined from listed contracts, with adjustment, "
        "constant maturity, returns and full lineage. Not instruments."),
        ("definition", "selection", "adjustment", "constant_maturity", "lineage", "series")),
    "instruments/futures/structures": (
        ("Futures structures: calendar spreads, butterflies, condors, strips, intercommodity, processing, location "
        "and quality spreads, composed from listed legs with stated sign conventions."),
        ("multi_leg", "calendar_spreads", "butterflies", "strips", "intercommodity", "processing",
         "location_and_quality")),
    "instruments/futures/sectors": (
        ("Futures sectors: each sector class wraps one generic contract and adds only the terms its sector needs. "
        "Weather futures belong in weather/ and commodity index futures in indices/; both can reuse the futures "
        "listing, position and settlement modules."),
        ("common", "energy", "power_and_gas", "metals", "agriculture", "livestock_and_dairy", "environmental",
         "freight", "industrial")),
    "instruments/futures/exposure": (
        ("Futures exposure: contracts, physical quantity, delivery period, settlement currency and fixed or unfixed "
        "quantity, as contractual facts. No delta, value-at-risk or hedge ratios are calculated."),
        ("contracts", "maturity", "delivery", "currency", "fixing")),
    "instruments/futures/resolution": (
        ("Futures resolution: contract, holding, settlement, margin, expiry, delivery and outputs, resolved in "
        "dependency order at an explicit cutoff. An instrument with no holding still resolves."),
        ("engine", "contract", "positions", "settlement", "expiry", "delivery", "limits", "reconciliation", "observations")),
    "instruments/swaps": (
        ("Commodity swaps: products, instruments and trades exchanging payment streams over several periods. "
        "Swaps define contractual exchanges and resolve them into dated obligations; they do not value swaps, "
        "build curves or model credit."),
        ("base", "types", "enums", "exceptions", "identifiers", "references", "metadata", "terms", "conventions", "classification", "requirements", "dependencies", "context", "protocols", "factory", "registry", "validation", "normalisation", "serialisation", "versioning", "fingerprinting", "batch")),
    "instruments/swaps/legs": (
        ("Swap legs, each with its own schedule, quantity, price rule and currency: fixed, floating, formula, "
        "total return, financing and fee legs."),
        ("base", "fixed", "floating", "formula", "total_return", "financing", "fees")),
    "instruments/swaps/contracts": (
        ("Swap contract variants composed from legs: fixed-floating, basis, differential, index, cross- "
        "currency, contracts for difference, production-linked, prepaid and physical exchange."),
        ("fixed_floating", "basis", "differential", "index", "cross_currency", "contracts_for_difference", "production_linked", "prepaid", "physical_exchange")),
    "instruments/swaps/schedules": (
        ("Per-leg calculation periods: generation, stubs, payment dates and alignment of legs with different "
        "frequencies."),
        ("periods", "generation", "stubs", "payment", "alignment")),
    "instruments/swaps/quantities": (
        ("Leg volume schedules: step, seasonal, amortising, rate-based and production-linked quantities, and "
        "their amendments."),
        ("schedules", "rates", "production", "amendments")),
    "instruments/swaps/pricing": (
        ("Floating price rules: benchmark references, averaging, pinned futures-based pricing, common pricing, "
        "formulas, lags, conversion, rounding and market disruption."),
        ("references", "averaging", "futures_based", "common_pricing", "formulas", "lagged", "conversion", "rounding", "disruption")),
    "instruments/swaps/features": (
        ("Contractual swap features: price bounds, extension, cancellation, volume rights and participation. "
        "Valuation of optional features belongs to Options."),
        ("bounds", "extension", "cancellation", "volume_rights", "participation")),
    "instruments/swaps/settlement": (
        ("Swap settlement: period determination, netting across legs by payment date, currency, parties and "
        "agreement, corrections, currency conversion, fees and termination amounts."),
        ("determination", "netting", "corrections", "currency", "fees", "termination")),
    "instruments/swaps/collateral": (
        ("Swap collateral records: bilateral agreements, cleared margin and resettable structures. "
        "Requirements are supplied, not calculated."),
        ("bilateral", "cleared", "resettable")),
    "instruments/swaps/lifecycle": (
        ("Swap lifecycle: a simple contract state with period-level fixing and payment state, confirmation, "
        "amendments, restructuring, novation, termination, compression and benchmark transition."),
        ("state", "confirmation", "amendments", "restructuring", "novation", "termination", "compression", "benchmark_transition")),
    "instruments/swaps/structures": (
        ("Swap structures: strips, calendar, processing, location and quality, baskets, back-to-back and hedge "
        "packages."),
        ("strips", "calendar", "processing", "location_and_quality", "baskets", "back_to_back", "hedge_packages")),
    "instruments/swaps/sectors": (
        ("Commodity-specific swap terms supplied as configuration: oil and products, gas and LNG, power, "
        "metals, agriculture, environmental, freight and industrial."),
        ("common", "oil_and_products", "gas_and_lng", "power", "metals", "agriculture", "environmental", "freight", "industrial")),
    "instruments/swaps/exposure": (
        ("Contractual swap exposure: volume, unfixed quantity, basis, currency and outstanding periods. No "
        "sensitivities are calculated."),
        ("volume", "fixing", "basis", "currency", "outstanding")),
    "instruments/swaps/market_data": (
        ("Swap market-data interfaces: price fields, curve requirements and valuation inputs for a later "
        "pricing engine."),
        ("prices", "requirements", "valuation")),
    "instruments/swaps/resolution": (
        ("Swap resolution: schedules, quantities, pricing and settlement resolved in dependency order at an "
        "explicit cutoff."),
        ("engine", "schedules", "quantities", "pricing", "settlement")),
    "instruments/swaps/generation": (
        ("Public swap interface: requirements, lifecycle, observables, payoffs, cash flows, obligations and "
        "exposures."),
        ("api", "lifecycle", "observables", "payoffs", "cashflows", "obligations", "exposures")),
    "instruments/swaps/results": (
        "Evaluated swap state: resolved swaps, period results, settlement results and diagnostics.",
        ("resolved_swap", "period_result", "settlement_result", "diagnostics")),
    "instruments/swaps/adapters": (
        ("Adapters for supplied swap records: confirmations, trades, clearing, fixings, collateral and forward "
        "strips. Records are converted only; nothing is fetched."),
        ("confirmations", "trade_records", "clearing_records", "fixing_records", "collateral_records", "forward_strips")),
    "instruments/base/support": (
        ("Support machinery shared by every instrument family: registry, schema migrations, fingerprints, "
        "serialisation and batch evaluation."),
        ("registry", "migrations", "fingerprints", "serialisation", "batch", "physical")),
    "core/calendar/rolling/strategies": (
        "Strategy components share the common trigger, selector and allocation engines.",
        ("constant_maturity", "index_based", "liquidity_based")),
}

_CAMEL = re.compile(r"^[A-Z][A-Za-z0-9]*[a-z][A-Za-z0-9]*$")
_UPPER = re.compile(r"^[A-Z][A-Z0-9_]+$")


def public_names(path: Path) -> list[tuple[str, bool]]:
    """``(name, defined_here)`` for a module's public names, in source order.

    ``defined_here`` is false for names its ``__all__`` re-exports from
    another module, so the defining module can be preferred.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = {(a.asname or a.name).split(".")[0] for node in tree.body
                if isinstance(node, (ast.Import, ast.ImportFrom)) for a in node.names}
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "__all__" for t in node.targets):
            return [(n, n not in imported) for n in ast.literal_eval(node.value)]
    names: list[str] = []
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            candidates = [node.name]
        elif isinstance(node, ast.Assign):
            if isinstance(node.value, ast.Call) and getattr(node.value.func, "id", "") in {"TypeVar", "ParamSpec"}:
                continue
            candidates = [t.id for t in node.targets if isinstance(t, ast.Name)]
            candidates = [n for n in candidates if _UPPER.match(n) or _CAMEL.match(n)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            candidates = [n for n in [node.target.id] if _UPPER.match(n) or _CAMEL.match(n)]
        elif isinstance(node, ast.TypeAlias):
            candidates = [node.name.id]
        else:
            continue
        names.extend(n for n in candidates if not n.startswith("_") and n not in names)
    return [(n, True) for n in names]


def exports(package: str, preferred: tuple[str, ...]) -> tuple[dict[str, str], list[str], list[str]]:
    """``(name -> module, collisions, subpackages)`` for one package."""
    folder = ROOT / package
    modules = sorted(p.stem for p in folder.glob("*.py") if p.stem != "__init__")
    order = [m for m in preferred if m in modules] + [m for m in modules if m not in preferred]
    mapping: dict[str, str] = {}
    collisions: list[str] = []
    found = {module: public_names(folder / f"{module}.py") for module in order}
    reexports = []
    for module in order:
        for name, defined in found[module]:
            if not defined:
                reexports.append((name, module))
            elif name in mapping:
                collisions.append(f"{name}: {mapping[name]} (kept) and {module}")
            else:
                mapping[name] = module
    for name, module in reexports:  # only when no package module defines the name itself
        mapping.setdefault(name, module)
    subpackages = sorted(p.parent.name for p in folder.glob("*/__init__.py"))
    return mapping, collisions, subpackages


def isort_key(name: str) -> tuple[int, str]:
    """isort/ruff order-by-type: CONSTANTS, then Classes, then everything else."""
    if name.isupper() or _UPPER.match(name):
        group = 0
    elif name[:1].isupper():
        group = 1
    else:
        group = 2
    return group, name.lower(), name  # ruff compares names case-insensitively


def all_key(name: str) -> tuple[int, str]:
    """ruff RUF022 order for ``__all__``: CONSTANTS, Classes, then the rest, each compared case-sensitively."""
    return isort_key(name)[0], name


def render(package: str, doc: str, preferred: tuple[str, ...]) -> str:
    mapping, collisions, subpackages = exports(package, preferred)
    by_module: dict[str, list[str]] = {}
    for name, module in mapping.items():
        by_module.setdefault(module, []).append(name)
    lines = [f'"""{doc}', "",
             "Every public name of the package's modules is available here and is",
             "loaded from its defining module on first access, so importing the",
             "package stays cheap and free of import cycles.", ""]
    if collisions:
        lines += ["Names defined in more than one module resolve to the first listed:", ""]
        lines += [f"- ``{c}``" for c in sorted(collisions)] + [""]
    lines += ["Generated by ``scripts/generate_lazy_exports.py``; rerun it after adding",
              "public names rather than editing this file.", '"""', "",
              "from __future__ import annotations", "", "from importlib import import_module"]
    if by_module:  # a package with no public names yet needs no type-checking block
        lines += ["from typing import TYPE_CHECKING", "", "if TYPE_CHECKING:"]
    for module in sorted(by_module):
        names = sorted(by_module[module], key=isort_key)
        lines.append(f"    from .{module} import (")
        lines += [f"        {n}," for n in names]
        lines.append("    )")
    lines += ["", "_EXPORTS = {"]
    for module in sorted(by_module):
        for name in sorted(by_module[module], key=isort_key):
            lines.append(f'    "{name}": ".{module}",')
    lines += ["}", f"_SUBPACKAGES = {tuple(subpackages)!r}", "",
              "__all__ = [",
              *[f'    "{n}",' for n in sorted(mapping, key=all_key)],
              "]", "", "",
              "def __getattr__(name: str):",
              "    if name in _SUBPACKAGES:",
              "        value = import_module(f\".{name}\", __name__)",
              "    elif name in _EXPORTS:",
              "        value = getattr(import_module(_EXPORTS[name], __name__), name)",
              "    else:",
              "        raise AttributeError(f\"module {__name__!r} has no attribute {name!r}\")",
              "    globals()[name] = value",
              "    return value", "", "",
              "def __dir__() -> list[str]:",
              "    return sorted(set(globals()) | set(__all__) | set(_SUBPACKAGES))", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="report stale files instead of writing")
    args = parser.parse_args(argv)
    stale = []
    for package, (doc, preferred) in PACKAGES.items():
        target = ROOT / package / "__init__.py"
        text = render(package, doc, preferred)
        if target.read_text(encoding="utf-8") != text:
            stale.append(package)
            if not args.check:
                target.write_text(text, encoding="utf-8", newline="\n")
    for package in stale:
        print(("stale: " if args.check else "wrote: ") + package)
    return 1 if args.check and stale else 0


if __name__ == "__main__":
    sys.exit(main())
