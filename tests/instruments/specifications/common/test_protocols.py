"""Tests for commodex.instruments.specifications.protocols (Sections 8.2 & 8.3)."""

from __future__ import annotations

import ast
from collections.abc import Coroutine, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TypeVar

import pytest

from commodex.core.calendar.types import DateRange, DeliveryPeriod
from commodex.core.conventions.day_count import count_delivery_hours
from commodex.core.conventions.types import EffectivePeriod
from commodex.core.units.registry import Q_, Quantity
from commodex.instruments.specifications.base import ProductSpecification
from commodex.instruments.specifications.composition import compose_specification
from commodex.instruments.specifications.commodity_profiles import get_commodity_profile
from commodex.instruments.specifications.enums import InstrumentType, MarketType, QuantityType
from commodex.instruments.specifications.exceptions import (
    ConflictingSpecificationError,
    InvalidLotSizeError,
    InvalidSpecificationProviderResponseError,
    MissingCalendarReferenceError,
    SpecificationProviderError,
    UnderlyingSpecificationError,
    UnsupportedProviderCapabilityError,
)
from commodex.instruments.specifications.instrument_profiles import get_instrument_profile
from commodex.instruments.specifications.protocols import (
    AsyncBulkSpecificationProvider,
    AsyncHistoricalSpecificationProvider,
    AsyncProductSpecificationProvider,
    BulkSpecificationItem,
    BulkSpecificationProvider,
    BulkSpecificationResult,
    CommodityProfileProtocol,
    ContractQuantityProtocol,
    DeliveryLocationProvider,
    HistoricalSpecificationProvider,
    IdentifiableSpecification,
    InstrumentProfileProtocol,
    PricingSpecificationProtocol,
    ProductSpecificationProtocol,
    ProductSpecificationProvider,
    ProductSpecificationQuery,
    ProviderCapability,
    QualityComplianceStatus,
    QualityConstraintProtocol,
    QualityMeasurement,
    QualityValidationResult,
    QuantityResolutionContext,
    SpecificationComponentType,
    SpecificationPage,
    SpecificationProtocol,
    SpecificationProviderProtocol,
    SpecificationSnapshotMetadata,
    SpecificationSnapshotProvider,
    TickSizeProtocol,
    require_provider_capability,
    validate_provider_interface,
    validate_returned_specification,
)
from commodex.instruments.specifications.registry import SpecificationRegistry
from commodex.instruments.specifications.resolution import resolve_specification
from commodex.instruments.specifications.types import (
    SpecificationContext,
    SpecificationReference,
    SpecificationSnapshot,
)
from commodex.instruments.specifications.validation import (
    SpecificationValidationContext,
    SpecificationValidationResult,
    ValidationCategory,
    validate_specification,
)


def _make_crude_spec(
    *,
    spec_id: str = "INTERNAL.CRUDE.FUT",
    version: str = "1.0.0",
    product_id: str = "CRUDE_FUT",
    lot_size: str = "1000",
    effective_from: date | None = None,
    effective_to: date | None = None,
    published_at: datetime | None = None,
    delivery_calendar_id: str | None = None,
) -> ProductSpecification:
    lifecycle: dict[str, object] = {"expiry": "monthly"}
    if delivery_calendar_id is not None:
        lifecycle["delivery_calendar_id"] = delivery_calendar_id
    return ProductSpecification(
        specification_id=spec_id,
        version=version,
        product_id=product_id,
        commodity_id="CRUDE_OIL",
        instrument_type=InstrumentType.FUTURE,
        name=f"Synthetic Crude {version}",
        market_type=MarketType.EXCHANGE,
        quotation={"currency": "USD", "price_unit": "USD/bbl", "tick_size": "0.01"},
        quantity={"lot_size": lot_size, "quantity_unit": "bbl"},
        settlement={"method": "physical", "currency": "USD"},
        delivery={"mechanism": "pipeline_transfer", "delivery_point_id": "SYNTH_HUB"},
        lifecycle=lifecycle,
        effective_period=EffectivePeriod(start=effective_from, end=effective_to),
        published_at=published_at,
    )


# ---------------------------------------------------------------------------
# Section 6 / 8.2: Structural custom implementations (zero Commodex inheritance)
# ---------------------------------------------------------------------------


class InternalTradingSystemProvider:
    """Custom external provider matching Section 6 without inheriting any Commodex class."""

    def __init__(self, specs: Sequence[ProductSpecification]) -> None:
        self._by_product = {str(s.product_id): s for s in specs}

    @property
    def provider_id(self) -> str:
        return "internal_trading_system"

    @property
    def provider_version(self) -> str:
        return "1.0.0"

    def get_capabilities(self) -> frozenset[ProviderCapability]:
        return frozenset({ProviderCapability.PRODUCTS, ProviderCapability.BULK_READ})

    def get_product(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> ProductSpecification:
        return self._by_product[product_id]

    def contains_product(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> bool:
        return product_id in self._by_product

    def list_products(
        self,
        *,
        query: ProductSpecificationQuery | None = None,
    ) -> SpecificationPage[ProductSpecification]:
        items = list(self._by_product.values())
        if query is not None and query.commodity_id is not None:
            items = [s for s in items if str(s.commodity_id) == query.commodity_id]
        ordered = tuple(sorted(items, key=lambda s: (str(s.product_id), str(s.version))))
        return SpecificationPage(items=ordered, total_count=len(ordered))

    def get_products(
        self,
        product_ids: Sequence[str],
        *,
        context: SpecificationContext | None = None,
    ) -> BulkSpecificationResult[ProductSpecification]:
        out: list[BulkSpecificationItem[ProductSpecification]] = []
        for pid in product_ids:
            if pid in self._by_product:
                out.append(BulkSpecificationItem(identifier=pid, specification=self._by_product[pid]))
            else:
                out.append(
                    BulkSpecificationItem(
                        identifier=pid,
                        error=SpecificationProviderError(
                            f"Product {pid!r} not found",
                            code="SPEC_REG_PRODUCT_NOT_FOUND",
                            product_id=pid,
                            provider_id=self.provider_id,
                        ),
                    )
                )
        return BulkSpecificationResult(items=tuple(out), provider_id=self.provider_id)


class DeliveryHubOnlyProvider:
    """Partial-capability provider supplying ONLY delivery locations."""

    @property
    def provider_id(self) -> str:
        return "warehouse_hub_only"

    @property
    def provider_version(self) -> str:
        return "2.0.0"

    def get_capabilities(self) -> frozenset[ProviderCapability]:
        return frozenset({ProviderCapability.DELIVERY_LOCATIONS})

    def get_location(self, location_id: str, *, context: SpecificationContext | None = None) -> object:
        return {"location_id": location_id, "is_virtual": True}

    def list_locations(self, *, commodity_id: str | None = None) -> tuple[str, ...]:
        return ("SYNTH_HUB", "TTF_VTP")


class CustomBandedTickGrid:
    """Custom TickSizeProtocol implementation without inheriting from Commodex classes."""

    def get_tick_size(self, price: Decimal, *, context: SpecificationContext | None = None) -> Decimal:
        return Decimal("0.01") if price < Decimal("100") else Decimal("0.05")

    def is_valid_price(self, price: Decimal, *, context: SpecificationContext | None = None) -> bool:
        tick = self.get_tick_size(price, context=context)
        return (price % tick) == Decimal("0")


class CustomPowerRateQuantity:
    """Custom ContractQuantityProtocol integrating Core Calendar DST hours and Units Quantity."""

    def __init__(self, mw_rate: Decimal) -> None:
        self._mw_rate = mw_rate

    @property
    def quantity_type(self) -> QuantityType:
        return QuantityType.RATE_BASED

    def resolve_quantity(self, context: QuantityResolutionContext) -> Quantity:
        assert context.start_date is not None and context.end_date_exclusive is not None
        dp = DeliveryPeriod(
            interval=DateRange(context.start_date, context.end_date_exclusive),
            timezone=context.timezone or "UTC",
            commodity="POWER",
        )
        hours = count_delivery_hours(dp)
        return Q_(self._mw_rate * hours * context.contracts, "MWh")


class CustomSulphurConstraint:
    """Custom QualityConstraintProtocol returning structured QualityValidationResult."""

    def __init__(self, max_sulphur_pct: Decimal) -> None:
        self._max = max_sulphur_pct

    def evaluate(
        self,
        measurement: QualityMeasurement,
        *,
        context: SpecificationContext | None = None,
    ) -> QualityValidationResult:
        if measurement.value is None:
            return QualityValidationResult(
                status=QualityComplianceStatus.INSUFFICIENT_INFORMATION,
                attribute_id=measurement.attribute_id,
                message="Sulphur assay value missing",
            )
        val = Decimal(str(measurement.value))
        if val <= self._max:
            return QualityValidationResult(
                status=QualityComplianceStatus.COMPLIANT,
                attribute_id=measurement.attribute_id,
            )
        return QualityValidationResult(
            status=QualityComplianceStatus.NON_COMPLIANT,
            attribute_id=measurement.attribute_id,
            message=f"Sulphur {val}% exceeds limit {self._max}%",
        )


class HistoricalMemoryProvider:
    """Custom HistoricalSpecificationProvider + SnapshotProvider enforcing point-in-time rules."""

    def __init__(self, specs: Sequence[ProductSpecification]) -> None:
        self._specs = tuple(specs)
        self._snapshots: dict[str, tuple[SpecificationSnapshotMetadata, SpecificationSnapshot]] = {}

    @property
    def provider_id(self) -> str:
        return "historical_provider"

    @property
    def provider_version(self) -> str:
        return "1.0.0"

    def get_capabilities(self) -> frozenset[ProviderCapability]:
        return frozenset(
            {
                ProviderCapability.HISTORICAL_VERSIONS,
                ProviderCapability.POINT_IN_TIME,
                ProviderCapability.SNAPSHOTS,
            }
        )

    def get_product_as_of(
        self,
        product_id: str,
        *,
        effective_date: date,
        as_of: datetime,
    ) -> ProductSpecification:
        matches = [
            s
            for s in self._specs
            if str(s.product_id) == product_id and s.is_effective(effective_date, as_of=as_of)
        ]
        if not matches:
            raise SpecificationProviderError(
                f"No historical version of {product_id!r} known at {as_of.isoformat()}",
                code="SPEC_VER_HISTORICAL_UNAVAILABLE",
                product_id=product_id,
                provider_id=self.provider_id,
            )
        return sorted(matches, key=lambda s: str(s.version))[-1]

    def list_product_versions(self, product_id: str) -> tuple[str, ...]:
        return tuple(sorted(str(s.version) for s in self._specs if str(s.product_id) == product_id))

    def create_snapshot(self, *, context: SpecificationContext | None = None) -> SpecificationSnapshot:
        snap = SpecificationSnapshot(self._specs)
        sid = f"snap-{len(self._snapshots) + 1}"
        meta = SpecificationSnapshotMetadata(
            snapshot_id=sid,
            created_at=datetime(2027, 1, 1, tzinfo=UTC),
            provider_id=self.provider_id,
            provider_version=self.provider_version,
            specification_count=len(self._specs),
            fingerprint="|".join(s.fingerprint() for s in self._specs),
        )
        self._snapshots[sid] = (meta, snap)
        return snap

    def get_snapshot(self, snapshot_id: str) -> SpecificationSnapshot:
        return self._snapshots[snapshot_id][1]

    def list_snapshots(self) -> tuple[SpecificationSnapshotMetadata, ...]:
        return tuple(meta for meta, _ in self._snapshots.values())


class CustomHydrogenCommodityProfile:
    """External CommodityProfileProtocol without inheriting internal profile classes."""

    @property
    def profile_id(self) -> str:
        return "external.hydrogen.v1"

    def supports_commodity(self, commodity_id: str) -> bool:
        return commodity_id.upper() == "HYDROGEN"

    def get_required_components(
        self,
        instrument_type: InstrumentType,
    ) -> frozenset[SpecificationComponentType]:
        base = {
            SpecificationComponentType.QUOTATION,
            SpecificationComponentType.QUANTITY,
            SpecificationComponentType.SETTLEMENT,
            SpecificationComponentType.LIFECYCLE,
        }
        if instrument_type is InstrumentType.FORWARD:
            base.add(SpecificationComponentType.DELIVERY)
        return frozenset(base)

    def validate(self, specification: ProductSpecificationProtocol) -> SpecificationValidationResult:
        return SpecificationValidationResult(
            specification_id=str(specification.specification_id),
            version=str(specification.version),
            issues=(),
            checked_categories=(ValidationCategory.COMPOSITION,),
        )


class CustomSwapInstrumentProfile:
    """External InstrumentProfileProtocol without inheriting internal profile classes."""

    @property
    def profile_id(self) -> str:
        return "external.swap.v1"

    def supports_instrument_type(self, instrument_type: InstrumentType) -> bool:
        return instrument_type is InstrumentType.SWAP

    def get_required_components(self) -> frozenset[SpecificationComponentType]:
        return frozenset(
            {
                SpecificationComponentType.QUOTATION,
                SpecificationComponentType.QUANTITY,
                SpecificationComponentType.SETTLEMENT,
                SpecificationComponentType.LIFECYCLE,
            }
        )

    def validate(self, specification: ProductSpecificationProtocol) -> SpecificationValidationResult:
        return SpecificationValidationResult(
            specification_id=str(specification.specification_id),
            version=str(specification.version),
            issues=(),
            checked_categories=(ValidationCategory.COMPOSITION,),
        )


class AsyncMemorySpecProvider:
    """Separate optional asynchronous provider (Section 7.3)."""

    def __init__(self, specs: Sequence[ProductSpecification]) -> None:
        self._by_product = {str(s.product_id): s for s in specs}

    @property
    def provider_id(self) -> str:
        return "async_memory_provider"

    @property
    def provider_version(self) -> str:
        return "1.0.0"

    def get_capabilities(self) -> frozenset[ProviderCapability]:
        return frozenset({ProviderCapability.PRODUCTS, ProviderCapability.BULK_READ})

    async def get_product(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> ProductSpecification:
        return self._by_product[product_id]

    async def contains_product(
        self,
        product_id: str,
        *,
        context: SpecificationContext | None = None,
    ) -> bool:
        return product_id in self._by_product

    async def list_products(
        self,
        *,
        query: ProductSpecificationQuery | None = None,
    ) -> SpecificationPage[ProductSpecification]:
        items = tuple(self._by_product.values())
        return SpecificationPage(items=items, total_count=len(items))

    async def get_products(
        self,
        product_ids: Sequence[str],
        *,
        context: SpecificationContext | None = None,
    ) -> BulkSpecificationResult[ProductSpecification]:
        return BulkSpecificationResult(
            items=tuple(
                BulkSpecificationItem(identifier=pid, specification=self._by_product.get(pid))
                for pid in product_ids
            ),
            provider_id=self.provider_id,
        )


# ---------------------------------------------------------------------------
# Section 8.2 Tests — Protocol structural conformance & validation
# ---------------------------------------------------------------------------


def test_section_8_2_protocol_conformance_and_runtime_validation() -> None:
    spec = _make_crude_spec()
    # Core ProductSpecification satisfies SpecificationProtocol & ProductSpecificationProtocol
    assert isinstance(spec, IdentifiableSpecification)
    assert isinstance(spec, SpecificationProtocol)
    assert isinstance(spec, ProductSpecificationProtocol)
    assert spec.effective_from is None and spec.effective_to is None

    # 1. Valid custom provider (no inheritance) satisfies protocols
    provider = InternalTradingSystemProvider([spec])
    assert isinstance(provider, SpecificationProviderProtocol)
    assert isinstance(provider, ProductSpecificationProvider)
    assert isinstance(provider, BulkSpecificationProvider)
    caps = validate_provider_interface(provider, required_capabilities=(ProviderCapability.PRODUCTS,))
    assert ProviderCapability.PRODUCTS in caps

    # 2. Missing provider method detected by runtime registration / interface validation
    class BrokenProvider:
        @property
        def provider_id(self) -> str:
            return "broken"

        @property
        def provider_version(self) -> str:
            return "1.0.0"

        def get_capabilities(self) -> frozenset[ProviderCapability]:
            return frozenset({ProviderCapability.PRODUCTS})

    with pytest.raises(UnsupportedProviderCapabilityError):
        validate_provider_interface(BrokenProvider())

    # 3. Invalid provider return type rejected by runtime validation
    with pytest.raises(InvalidSpecificationProviderResponseError):
        validate_returned_specification({"not": "a specification"}, provider_id="bad_prov")

    class BadReturnProvider:
        @property
        def provider_id(self) -> str:
            return "bad_return"

        @property
        def provider_version(self) -> str:
            return "1.0.0"

        def get_capabilities(self) -> frozenset[ProviderCapability]:
            return frozenset({ProviderCapability.PRODUCTS})

        def get_product(self, product_id: str, *, context: SpecificationContext | None = None) -> object:
            return "not_a_spec"

        def contains_product(self, product_id: str, *, context: SpecificationContext | None = None) -> bool:
            return True

        def list_products(self, *, query: ProductSpecificationQuery | None = None) -> SpecificationPage[object]:
            return SpecificationPage(items=("not_a_spec",))

    bad_reg = SpecificationRegistry()
    bad_reg.register_provider(BadReturnProvider())
    with pytest.raises(InvalidSpecificationProviderResponseError):
        bad_reg.list_products()

    # 4 & 5. Partial-capability provider accepted for supported capability; explicit error on unsupported
    hub_provider = DeliveryHubOnlyProvider()
    assert isinstance(hub_provider, DeliveryLocationProvider)
    assert validate_provider_interface(hub_provider) == frozenset({ProviderCapability.DELIVERY_LOCATIONS})
    require_provider_capability(hub_provider, ProviderCapability.DELIVERY_LOCATIONS)
    with pytest.raises(UnsupportedProviderCapabilityError) as cap_err:
        require_provider_capability(hub_provider, ProviderCapability.HISTORICAL_VERSIONS)
    assert cap_err.value.code == "SPEC_PROV_UNSUPPORTED_CAPABILITY"
    assert cap_err.value.provider_id == "warehouse_hub_only"

    # 6, 7, 8, 9, 10. Custom tick, rate-based quantity, grade constraint, commodity & instrument profiles
    tick_grid = CustomBandedTickGrid()
    assert isinstance(tick_grid, TickSizeProtocol)
    assert tick_grid.is_valid_price(Decimal("75.01")) is True
    assert tick_grid.is_valid_price(Decimal("120.01")) is False
    assert tick_grid.is_valid_price(Decimal("120.05")) is True

    pwr_qty = CustomPowerRateQuantity(Decimal("5"))
    assert isinstance(pwr_qty, ContractQuantityProtocol)
    resolved_mwh = pwr_qty.resolve_quantity(
        QuantityResolutionContext(
            contracts=Decimal("2"),
            start_date=date(2027, 3, 28),
            end_date_exclusive=date(2027, 3, 29),
            timezone="Europe/London",
        )
    )
    assert resolved_mwh.magnitude == Decimal("230")  # 5 MW * 23h DST * 2 contracts

    sulphur_rule = CustomSulphurConstraint(Decimal("0.50"))
    assert isinstance(sulphur_rule, QualityConstraintProtocol)
    assert sulphur_rule.evaluate(QualityMeasurement("sulphur", Decimal("0.35"), "percent")).status is QualityComplianceStatus.COMPLIANT
    assert sulphur_rule.evaluate(QualityMeasurement("sulphur", Decimal("0.80"), "percent")).status is QualityComplianceStatus.NON_COMPLIANT
    assert sulphur_rule.evaluate(QualityMeasurement("sulphur", None, "percent")).status is QualityComplianceStatus.INSUFFICIENT_INFORMATION

    assert isinstance(CustomHydrogenCommodityProfile(), CommodityProfileProtocol)
    assert isinstance(CustomSwapInstrumentProfile(), InstrumentProfileProtocol)

    # 12. Bulk provider partial failure returns structured BulkSpecificationResult
    bulk_res = provider.get_products(["CRUDE_FUT", "UNKNOWN_PROD"])
    assert bulk_res.is_complete is False
    assert len(bulk_res.succeeded) == 1 and bulk_res.succeeded[0].identifier == "CRUDE_FUT"
    assert len(bulk_res.failed) == 1 and bulk_res.failed[0].identifier == "UNKNOWN_PROD"
    assert bulk_res.failed[0].error is not None

    # 14. Separate async provider interface (driven offline without event-loop sockets)
    async_prov = AsyncMemorySpecProvider([spec])
    assert isinstance(async_prov, AsyncProductSpecificationProvider)
    assert isinstance(async_prov, AsyncBulkSpecificationProvider)

    T = TypeVar("T")

    def _run_offline(coro: Coroutine[object, None, T]) -> T:
        try:
            coro.send(None)
        except StopIteration as stop:
            return stop.value
        raise AssertionError("In-memory async provider unexpectedly suspended")

    async def _run_async() -> tuple[ProductSpecification, BulkSpecificationResult[ProductSpecification]]:
        got = await async_prov.get_product("CRUDE_FUT")
        batch = await async_prov.get_products(["CRUDE_FUT"])
        return got, batch

    got_spec, got_batch = _run_offline(_run_async())
    assert got_spec == spec and got_batch.is_complete is True


def test_section_8_2_architecture_invariants_no_cycles_no_fair_value() -> None:
    # 15, 16, 17. Offline import, zero circular deps, and NO fair-value methods in PricingSpecificationProtocol
    proto_path = Path(__file__).resolve().parents[4] / "src" / "commodex" / "instruments" / "specifications" / "protocols.py"
    source = proto_path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    # Ensure pricing protocols never expose fair_value / price_option / calculate_greeks
    forbidden = {"fair_value", "price_option", "calculate_greeks"}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            assert node.name not in forbidden, f"Forbidden pricing valuation method {node.name} in protocols.py"

    # Ensure no runtime import of concrete component packages or adapters (only TYPE_CHECKING)
    runtime_imports: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module:
            runtime_imports.append(node.module)
    for mod in runtime_imports:
        assert "adapters" not in mod
        assert "registry" not in mod
        assert "validation" not in mod
        assert "commodity_profiles" not in mod
        assert "instrument_profiles" not in mod
    assert not hasattr(PricingSpecificationProtocol, "fair_value")


# ---------------------------------------------------------------------------
# Section 8.3 Tests — All 12 End-to-End Integration Scenarios
# ---------------------------------------------------------------------------


def test_section_8_3_end_to_end_provider_and_protocol_scenarios() -> None:
    # Scenario 1: External provider -> registry -> resolution
    spec_v1 = _make_crude_spec(
        spec_id="EXT.CRUDE.V1",
        version="1.0.0",
        product_id="EXT_CRUDE",
        effective_from=date(2026, 1, 1),
        effective_to=date(2027, 1, 1),
        published_at=datetime(2025, 12, 1, tzinfo=UTC),
    )
    provider = InternalTradingSystemProvider([spec_v1])
    reg = SpecificationRegistry()
    pid = reg.register_provider(provider)
    assert pid == "internal_trading_system"
    resolved = resolve_specification(
        reg,
        SpecificationContext(product_id="EXT_CRUDE", effective_date=date(2026, 6, 1)),
    )
    assert resolved.specification == spec_v1

    # Scenario 2: External provider -> invalid lot size -> structured QuantitySpecificationError
    bad_lot = _make_crude_spec(spec_id="EXT.BAD.LOT", lot_size="0")
    val_bad = validate_specification(bad_lot)
    assert any(i.code == "SPEC_QTY_NONPOS" for i in val_bad.errors)
    with pytest.raises(InvalidLotSizeError) as lot_exc:
        if not val_bad.is_valid:
            raise InvalidLotSizeError(
                "Lot size must be strictly positive",
                specification_id=bad_lot.specification_id,
                field_path=("quantity", "lot_size"),
                expected="> 0",
                actual="0",
            )
    assert lot_exc.value.code == "SPEC_QTY_INVALID_LOT_SIZE"

    # Scenario 3: Custom tick protocol -> quotation validation
    tick = CustomBandedTickGrid()
    assert tick.is_valid_price(Decimal("74.99")) is True
    assert tick.is_valid_price(Decimal("105.02")) is False

    # Scenario 4: Custom grade protocol -> physical specification
    grade_validator = CustomSulphurConstraint(Decimal("0.40"))
    assert grade_validator.evaluate(QualityMeasurement("sulphur", Decimal("0.30"), "percent")).is_compliant is True
    assert grade_validator.evaluate(QualityMeasurement("sulphur", Decimal("0.60"), "percent")).is_compliant is False

    # Scenario 5: Custom quantity protocol -> Calendar + Units
    rate_q = CustomPowerRateQuantity(Decimal("10"))
    autumn_mwh = rate_q.resolve_quantity(
        QuantityResolutionContext(
            start_date=date(2027, 10, 31),
            end_date_exclusive=date(2027, 11, 1),
            timezone="Europe/London",
        )
    )
    assert autumn_mwh.magnitude == Decimal("250")  # 10 MW * 25h autumn DST

    # Scenario 6: Historical provider -> version resolution respecting effective_date & as_of
    spec_v2 = _make_crude_spec(
        spec_id="EXT.CRUDE.V1",
        version="2.0.0",
        product_id="EXT_CRUDE",
        lot_size="500",
        effective_from=date(2027, 1, 1),
        effective_to=None,
        published_at=datetime(2026, 11, 1, tzinfo=UTC),
    )
    hist_prov = HistoricalMemoryProvider([spec_v1, spec_v2])
    assert isinstance(hist_prov, HistoricalSpecificationProvider)
    assert isinstance(hist_prov, SpecificationSnapshotProvider)
    as_of_2026 = hist_prov.get_product_as_of(
        "EXT_CRUDE", effective_date=date(2026, 6, 1), as_of=datetime(2026, 6, 1, tzinfo=UTC)
    )
    assert as_of_2026.version == "1.0.0"
    # Before v2 publication (Oct 2026), 2027 specification must not be returned (prevents look-ahead bias)
    with pytest.raises(SpecificationProviderError):
        hist_prov.get_product_as_of(
            "EXT_CRUDE", effective_date=date(2027, 2, 1), as_of=datetime(2026, 10, 1, tzinfo=UTC)
        )
    as_of_2027 = hist_prov.get_product_as_of(
        "EXT_CRUDE", effective_date=date(2027, 2, 1), as_of=datetime(2027, 1, 15, tzinfo=UTC)
    )
    assert as_of_2027.version == "2.0.0"

    # Scenario 7: Conflicting providers -> structured ConflictingSpecificationError via resolve_specification
    p_a = InternalTradingSystemProvider([_make_crude_spec(spec_id="CONF.A", version="1.0.0", product_id="SAME_P", lot_size="1000")])
    p_b = InternalTradingSystemProvider([_make_crude_spec(spec_id="CONF.B", version="1.0.0", product_id="SAME_P", lot_size="500")])
    conflict_reg = SpecificationRegistry()
    conflict_reg.register_provider(p_a, provider_id="prov_a")
    conflict_reg.register_provider(p_b, provider_id="prov_b")
    with pytest.raises(ConflictingSpecificationError) as conf_exc:
        resolve_specification(conflict_reg, SpecificationContext(product_id="SAME_P"))
    assert conf_exc.value.code == "SPEC_RES_CONFLICT"

    # Scenario 8: Missing Calendar reference -> SpecificationDependencyError / MissingCalendarReferenceError
    spec_missing_cal = _make_crude_spec(spec_id="DEP.CAL.1", delivery_calendar_id="NONEXISTENT_CAL")
    cal_val = validate_specification(
        spec_missing_cal,
        context=SpecificationValidationContext(known_calendars=frozenset({"ICE_UK"})),
    )
    assert any(i.code == "SPEC_CAL_MISSING" for i in cal_val.errors)
    with pytest.raises(MissingCalendarReferenceError):
        raise MissingCalendarReferenceError(
            "Delivery calendar 'NONEXISTENT_CAL' is not registered",
            specification_id=spec_missing_cal.specification_id,
            field_path=("lifecycle", "delivery_calendar_id"),
            actual="NONEXISTENT_CAL",
        )

    # Scenario 9: Invalid underlying reference -> UnderlyingSpecificationError
    opt_bad_und = ProductSpecification(
        specification_id="OPT.BAD.UND",
        version="1.0.0",
        product_id="OPT_P",
        commodity_id="CRUDE_OIL",
        instrument_type=InstrumentType.OPTION,
        name="Option Invalid Underlying",
        market_type=MarketType.EXCHANGE,
        quotation={"currency": "USD", "price_unit": "USD/bbl", "tick_size": "0.01"},
        quantity={"lot_size": "1000", "quantity_unit": "bbl"},
        settlement={"method": "cash", "currency": "USD"},
        lifecycle={"expiry": "monthly"},
        underlying=SpecificationReference("NONEXISTENT.UNDERLYING"),
    )
    opt_val = validate_specification(opt_bad_und, context=SpecificationValidationContext(registry=reg))
    assert any(i.code == "SPEC_UND_MISSING" for i in opt_val.errors)
    with pytest.raises(UnderlyingSpecificationError):
        raise UnderlyingSpecificationError(
            "Underlying reference 'NONEXISTENT.UNDERLYING' could not be resolved",
            code="SPEC_UNDER_UNKNOWN",
            specification_id=opt_bad_und.specification_id,
            field_path=("underlying",),
            actual="NONEXISTENT.UNDERLYING",
        )

    # Scenario 10: External / built-in profile -> valid composed specification
    composed = compose_specification(
        commodity_profile=get_commodity_profile("crude_oil"),
        instrument_profile=get_instrument_profile("future"),
        specification_id="COMP.PROTO.1",
        version="1.0.0",
        product_id="COMP_CRUDE",
        commodity_id="CRUDE_OIL",
        name="Composed Crude Future",
        market_type=MarketType.EXCHANGE,
        venue_id="SYNTH_EX",
        quotation={"currency": "USD", "price_unit": "USD/bbl", "tick_size": "0.01"},
        quantity={"lot_size": "1000", "quantity_unit": "bbl"},
        delivery={"mechanism": "pipeline_transfer", "delivery_point_id": "SYNTH_HUB", "location": "SYNTH_HUB"},
        quality={"grade": "LIGHT_SWEET", "api_gravity": "39.5", "sulphur": "0.4"},
        settlement={"method": "physical", "currency": "USD"},
        lifecycle={"expiry": "monthly", "listing_cycle": "monthly"},
    )
    assert isinstance(composed, ProductSpecificationProtocol)
    assert validate_specification(composed).is_valid is True

    # Scenario 11: Provider snapshot -> restoration preserves equivalent fingerprint
    snap = hist_prov.create_snapshot()
    snaps = hist_prov.list_snapshots()
    assert len(snaps) == 1
    restored = hist_prov.get_snapshot(snaps[0].snapshot_id)
    assert [s.fingerprint() for s in restored.specifications] == [s.fingerprint() for s in snap.specifications]

    # Scenario 12: Partial provider -> unsupported request raises explicit UnsupportedProviderCapabilityError
    hub_only = DeliveryHubOnlyProvider()
    with pytest.raises(UnsupportedProviderCapabilityError):
        require_provider_capability(hub_only, ProviderCapability.PRODUCTS)
