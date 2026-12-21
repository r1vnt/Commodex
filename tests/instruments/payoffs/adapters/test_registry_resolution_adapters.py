"""Comprehensive tests for Payoff Registry, Multi-Dimensional Resolution, Security Allowlisting, and Adapters."""

from __future__ import annotations

import importlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from commodex.core.conventions.types import EffectivePeriod
from commodex.instruments.payoffs.adapters import (
    CompositePayoffAdapter,
    CustomPayoffAdapter,
    ExpressionProviderAdapter,
    InMemoryPayoffAdapter,
    JsonPayoffAdapter,
    MappingPayoffAdapter,
    PayoffProviderAdapter,
    ProviderConflictPolicy,
    SnapshotPayoffAdapter,
    deserialise_payoff_definition_json,
    serialise_payoff_definition_json,
    validate_external_config_payload,
    validate_payoff_adapter,
)
from commodex.instruments.payoffs.enums import PayoffType
from commodex.instruments.payoffs.evaluation import evaluate
from commodex.instruments.payoffs.exceptions import (
    AmbiguousPayoffResolutionError,
    PayoffAliasCycleError,
    PayoffNotFoundError,
    UntrustedImplementationError,
)
from commodex.instruments.payoffs.expressions.arithmetic import Add, Multiply
from commodex.instruments.payoffs.expressions.constants import Constant
from commodex.instruments.payoffs.expressions.variables import ContractParameter, ObservableValue
from commodex.instruments.payoffs.primitives.types import DimensionalValue
from commodex.instruments.payoffs.protocols import PayoffDefinitionProvider, PayoffResolutionContext
from commodex.instruments.payoffs.registry import (
    PayoffRegistry,
    contains_payoff,
    create_snapshot,
    get_effective_version,
    get_payoff,
    list_payoffs,
    register_evaluator,
    register_expression_function,
    register_implementation,
    register_payoff,
    register_payoff_alias,
    register_payoffs,
    register_provider,
    resolve_payoff_alias,
    restore_snapshot,
)
from commodex.instruments.payoffs.resolution import (
    resolve_payoff_definition,
    resolve_payoff_implementation,
)
from commodex.instruments.payoffs.types import PayoffDefinition, PayoffExpression
from commodex.instruments.payoffs.vanilla.call import CallPayoff

_UTC = timezone.utc
_PUB_1 = datetime(2025, 1, 1, 0, 0, tzinfo=_UTC)
_PUB_2 = datetime(2026, 1, 1, 0, 0, tzinfo=_UTC)


# ---------------------------------------------------------------------------
# 1. All 12 adapter modules + registry/resolution/protocols/exceptions importable
# ---------------------------------------------------------------------------
_MODULES = (
    "commodex.instruments.payoffs.exceptions",
    "commodex.instruments.payoffs.protocols",
    "commodex.instruments.payoffs.registry",
    "commodex.instruments.payoffs.resolution",
    "commodex.instruments.payoffs.adapters",
    "commodex.instruments.payoffs.adapters.base",
    "commodex.instruments.payoffs.adapters.protocols",
    "commodex.instruments.payoffs.adapters.memory",
    "commodex.instruments.payoffs.adapters.mapping",
    "commodex.instruments.payoffs.adapters.json",
    "commodex.instruments.payoffs.adapters.snapshot",
    "commodex.instruments.payoffs.adapters.composite",
    "commodex.instruments.payoffs.adapters.expression_provider",
    "commodex.instruments.payoffs.adapters.payoff_provider",
    "commodex.instruments.payoffs.adapters.custom",
    "commodex.instruments.payoffs.adapters.validation",
)


@pytest.mark.parametrize("mod_path", _MODULES)
def test_all_registry_resolution_and_adapter_modules_importable(mod_path: str) -> None:
    assert importlib.import_module(mod_path) is not None


# ---------------------------------------------------------------------------
# 2. All 14 Registry API Functions, Alias Cycles, Versioning & Snapshots
# ---------------------------------------------------------------------------
def test_registry_full_lifecycle_aliases_versions_and_snapshots() -> None:
    reg = PayoffRegistry()

    # 1. Registered mathematical payoff type / trusted implementation
    impl = register_implementation(
        "std_vanilla_call",
        PayoffType.VANILLA,
        CallPayoff,
        capabilities=("cash_settled", "european"),
        specification_references=("SPEC_WTI_OPT",),
        registry=reg,
    )
    assert impl.implementation_id == "std_vanilla_call"

    # 2. Configured versioned payoff definitions (separate objects from type & evaluation)
    d_v1 = PayoffDefinition(
        payoff_id="WTI_CALL_STD",
        payoff_type=PayoffType.VANILLA,
        version="1.0",
        currency="USD",
        effective_period=EffectivePeriod(start=date(2025, 1, 1), end=date(2026, 1, 1)),
        parameters={"strike_basis": "settlement"},
    )
    d_v2 = PayoffDefinition(
        payoff_id="WTI_CALL_STD",
        payoff_type=PayoffType.VANILLA,
        version="2.0",
        currency="USD",
        effective_period=EffectivePeriod(start=date(2026, 1, 1), end=None),
        parameters={"strike_basis": "asian_close"},
    )
    d_swap = PayoffDefinition(payoff_id="HH_SWAP_STD", payoff_type=PayoffType.LINEAR, version="1.0", currency="USD")

    register_payoff(
        d_v1,
        published_at=_PUB_1,
        specification_references=("SPEC_WTI_OPT",),
        capabilities=("cash_settled",),
        implementation_id="std_vanilla_call",
        registry=reg,
    )
    register_payoffs((d_v2, d_swap), published_at=_PUB_2, registry=reg)

    assert contains_payoff("WTI_CALL_STD", version="1.0", registry=reg)
    assert contains_payoff("WTI_CALL_STD", version="2.0", registry=reg)
    assert list_payoffs(registry=reg) == ("HH_SWAP_STD", "WTI_CALL_STD")
    assert list_payoffs(payoff_type=PayoffType.VANILLA, include_versions=True, registry=reg) == (
        "WTI_CALL_STD@1.0",
        "WTI_CALL_STD@2.0",
    )

    # Aliases + cycle rejection
    register_payoff_alias("CRUDE_CALL", "WTI_CALL_STD", registry=reg)
    register_payoff_alias("WTI_OPT_LEGACY", "CRUDE_CALL", registry=reg)
    assert resolve_payoff_alias("WTI_OPT_LEGACY", registry=reg) == "WTI_CALL_STD"
    with pytest.raises(PayoffAliasCycleError):
        register_payoff_alias("WTI_CALL_STD", "WTI_OPT_LEGACY", registry=reg)

    # Effective-date & knowledge-time version resolution
    assert get_effective_version("CRUDE_CALL", effective_date=date(2025, 6, 1), registry=reg).version == "1.0"
    assert get_effective_version("CRUDE_CALL", effective_date=date(2026, 6, 1), registry=reg).version == "2.0"
    # Before _PUB_2, v2.0 is NOT yet known (no look-ahead!)
    assert get_payoff("CRUDE_CALL", knowledge_time=datetime(2025, 6, 1, tzinfo=_UTC), registry=reg).version == "1.0"
    with pytest.raises(PayoffNotFoundError):
        get_payoff("WTI_CALL_STD", version="2.0", knowledge_time=datetime(2025, 6, 1, tzinfo=_UTC), registry=reg)

    # Custom expression function & custom evaluator
    register_expression_function("double_val", lambda x: x * 2, registry=reg)
    assert "double_val" in reg.function_registry.list_names()
    ev_entry = register_evaluator("custom_ev", object(), payoff_types=(PayoffType.CUSTOM,), registry=reg)
    assert reg.get_evaluator("custom_ev") == ev_entry

    # Snapshot & restore (isolating mutations cleanly)
    snap = create_snapshot(snapshot_id="SNAP_2026", created_at=_PUB_2, registry=reg)
    snap_adapter = SnapshotPayoffAdapter(snap)
    register_payoff(PayoffDefinition(payoff_id="TEMP_ONLY", payoff_type=PayoffType.FIXED, currency="USD"), registry=reg)
    assert contains_payoff("TEMP_ONLY", registry=reg)
    assert "TEMP_ONLY" not in snap_adapter.list_payoff_ids()

    restore_snapshot(snap, registry=reg)
    assert not contains_payoff("TEMP_ONLY", registry=reg)
    assert contains_payoff("WTI_CALL_STD", version="2.0", registry=reg)


# ---------------------------------------------------------------------------
# 3. Multi-Dimensional Resolution & Strict Ambiguity Rejection
# ---------------------------------------------------------------------------
def test_multi_dimensional_resolution_and_conflict_rejection() -> None:
    reg = PayoffRegistry()

    # Two equally applicable implementations for VANILLA -> MUST raise AmbiguousPayoffResolutionError!
    reg.register_implementation("impl_a", PayoffType.VANILLA, CallPayoff, capabilities=("cash",))
    reg.register_implementation("impl_b", PayoffType.VANILLA, CallPayoff, capabilities=("cash",))

    with pytest.raises(AmbiguousPayoffResolutionError) as exc_info:
        resolve_payoff_implementation(
            PayoffType.VANILLA,
            context=PayoffResolutionContext(required_capabilities=frozenset({"cash"})),
            registry=reg,
        )
    assert set(exc_info.value.candidates) == {"impl_a", "impl_b"}

    # Distinct specification_reference breaks ambiguity cleanly!
    reg.register_implementation(
        "impl_spec_cme",
        PayoffType.VANILLA,
        CallPayoff,
        capabilities=("cash",),
        specification_references=("CME_LO",),
    )
    resolved_impl = resolve_payoff_implementation(
        PayoffType.VANILLA,
        context=PayoffResolutionContext(specification_reference="CME_LO", required_capabilities=frozenset({"cash"})),
        registry=reg,
    )
    assert resolved_impl.implementation_id == "impl_spec_cme"

    # Resolution by contractual parameters & payoff type
    reg.register_payoff(
        PayoffDefinition(payoff_id="LNG_A", payoff_type=PayoffType.CUSTOM, currency="USD", parameters={"basin": "atlantic"}),
        is_custom=True,
    )
    reg.register_payoff(
        PayoffDefinition(payoff_id="LNG_P", payoff_type=PayoffType.CUSTOM, currency="USD", parameters={"basin": "pacific"}),
        is_custom=True,
    )
    res_def = resolve_payoff_definition(
        PayoffResolutionContext(payoff_type=PayoffType.CUSTOM, contractual_parameters={"basin": "pacific"}),
        registry=reg,
    )
    assert res_def.payoff_id == "LNG_P"

    # Disallowing custom definitions excludes them cleanly
    with pytest.raises(PayoffNotFoundError):
        resolve_payoff_definition(
            PayoffResolutionContext(
                payoff_type=PayoffType.CUSTOM,
                contractual_parameters={"basin": "pacific"},
                allow_custom_definitions=False,
            ),
            registry=reg,
        )


# ---------------------------------------------------------------------------
# 4. External Providers (Proprietary LNG Formula), Adapters & Security Allowlist
# ---------------------------------------------------------------------------
def test_external_proprietary_lng_provider_adapters_and_security(tmp_path: Path) -> None:
    # Proprietary LNG pricing formula: slope * JCC + constant (supplied externally!)
    lng_ast = Add(
        Multiply(ContractParameter("slope"), ObservableValue("JCC")),
        ContractParameter("constant"),
    )
    lng_def = PayoffDefinition(
        payoff_id="LNG_PROPRIETARY_DES",
        payoff_type=PayoffType.CUSTOM,
        version="1.0",
        currency="USD",
        expression=PayoffExpression(expression_id="lng_slope_expr", root=lng_ast),
        parameters={"formula": "s_curve_linear"},
    )

    # CustomPayoffAdapter implementing PayoffDefinitionProvider
    custom_prov = CustomPayoffAdapter(
        provider_id="internal_lng_desk",
        resolver=lambda pid, ctx: lng_def if pid == "LNG_PROPRIETARY_DES" else None,
        lister=lambda: ("LNG_PROPRIETARY_DES",),
    )
    assert isinstance(custom_prov, PayoffDefinitionProvider)
    assert validate_payoff_adapter(custom_prov).is_valid

    reg = PayoffRegistry()
    register_provider(custom_prov, registry=reg)

    resolved = get_payoff("LNG_PROPRIETARY_DES", registry=reg)
    assert resolved.payoff_id == "LNG_PROPRIETARY_DES"

    # Evaluate the externally supplied declarative LNG formula cleanly: 0.145 * 80 + 0.60 = 12.20 USD
    eval_out = evaluate(resolved, {"JCC": Decimal("80"), "slope": Decimal("0.145"), "constant": Decimal("0.60")})
    assert eval_out.result.is_complete
    assert eval_out.result.components[0].amount == Decimal("12.200")  # type: ignore[attr-defined]

    # JSON adapter roundtrip + file loading
    json_str = serialise_payoff_definition_json(lng_def)
    roundtripped = deserialise_payoff_definition_json(json_str)
    assert str(roundtripped.payoff_id) == "LNG_PROPRIETARY_DES"
    json_file = tmp_path / "payoffs.json"
    json_file.write_text(json_str, encoding="utf-8")
    file_adapter = JsonPayoffAdapter.from_file(json_file)
    assert file_adapter.get_payoff_definition("LNG_PROPRIETARY_DES").version == "1.0"

    # Security: external config with executable code or un-allowlisted implementation MUST be rejected!
    evil_payload = {"payoff_id": "EVIL", "code": "__import__('os').system('echo pwn')"}
    assert not validate_external_config_payload(evil_payload).is_valid
    with pytest.raises(UntrustedImplementationError, match="forbidden executable key"):
        MappingPayoffAdapter({"EVIL": evil_payload})
    with pytest.raises(UntrustedImplementationError, match="forbidden executable key"):
        JsonPayoffAdapter.from_json_str(json.dumps(evil_payload))

    unlisted_payload = {"payoff_id": "CUSTOM_X", "implementation_id": "rogue_impl"}
    with pytest.raises(UntrustedImplementationError, match="un-allowlisted implementation_id"):
        MappingPayoffAdapter({"CUSTOM_X": unlisted_payload}, allowlisted_implementations=("std_vanilla_call",))

    # Allowlisted implementation_id succeeds cleanly
    ok_adapter = MappingPayoffAdapter(
        {"CUSTOM_OK": {"payoff_id": "CUSTOM_OK", "implementation_id": "std_vanilla_call", "currency": "USD"}},
        allowlisted_implementations=("std_vanilla_call",),
    )
    assert ok_adapter.get_payoff_definition("CUSTOM_OK").parameters["implementation_id"] == "std_vanilla_call"

    # Untrusted implementation registration rejected
    with pytest.raises(UntrustedImplementationError):
        reg.register_implementation("untrusted_fn", PayoffType.CUSTOM, lambda: None, trusted=False)

    # CompositePayoffAdapter conflict rejection vs explicit ordered precedence
    mem1 = InMemoryPayoffAdapter(provider_id="p1", definitions=(lng_def,))
    mem2 = InMemoryPayoffAdapter(provider_id="p2", definitions=(lng_def,))
    comp_strict = CompositePayoffAdapter((mem1, mem2), conflict_policy=ProviderConflictPolicy.RAISE_ON_CONFLICT)
    with pytest.raises(AmbiguousPayoffResolutionError):
        comp_strict.get_payoff_definition("LNG_PROPRIETARY_DES")

    comp_ord = CompositePayoffAdapter((mem1, mem2), conflict_policy=ProviderConflictPolicy.ORDERED_PRECEDENCE)
    assert comp_ord.get_payoff_definition("LNG_PROPRIETARY_DES").payoff_id == "LNG_PROPRIETARY_DES"

    # ExpressionProviderAdapter & PayoffProviderAdapter
    expr_prov = ExpressionProviderAdapter({"LNG_EXPR": lng_ast}, default_currency="USD")
    assert expr_prov.get_payoff_definition("LNG_EXPR").expression is not None
    reg_prov = PayoffProviderAdapter(reg)
    assert reg_prov.get_payoff_definition("LNG_PROPRIETARY_DES").payoff_id == "LNG_PROPRIETARY_DES"
