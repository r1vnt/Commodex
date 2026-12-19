"""Orthogonal commodity and instrument classification engine (Section 6).

Combines Commodex's commodity taxonomy (:class:`CommoditySector`, :class:`CommodityId`)
with the independent instrument taxonomy (:class:`InstrumentType`,
:class:`EconomicStructure`, :class:`ContractStructure`, :class:`MarketType`,
:class:`ClearingType`, :class:`QuantityType`, :class:`UnderlyingType`,
:class:`TemporalStructure`, :class:`ObservationStructure`, and settlement method).

All classifications are derived strictly from explicit instrument attributes,
contractual terms, capabilities, optionalities, and optional product
specifications—never from Python class names.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from enum import Enum, StrEnum
from typing import Any, Self

from ...core.conventions.settlement.enums import SettlementMethod
from ..specifications.classification import DEFAULT_COMMODITY_TAXONOMY
from ..specifications.identifiers import CommodityId, _text
from .base import BaseInstrument, CompositeInstrument
from .enums import (
    ClearingType,
    CommoditySector,
    ContractStructure,
    EconomicStructure,
    InstrumentCapability,
    InstrumentType,
    MarketType,
    QuantityType,
    SettlementType,
    UnderlyingType,
    ValidationSeverity,
)
from .types import (
    InstrumentValidationIssue,
    InstrumentValidationResult,
    _opt_text,
)

__all__ = (
    # Section 6.2 additional orthogonal enums
    "DomainClassification",
    "TemporalStructure",
    "ObservationStructure",
    # Section 6.1 classification record
    "InstrumentClassification",
    # Section 6.3 required public functions
    "classify_instrument",
    "get_classification",
    "is_derivative",
    "is_financial",
    "is_physical",
    "is_linear",
    "is_non_linear",
    "is_multi_leg",
    "is_path_dependent",
    "is_contingent",
    "has_delivery_exposure",
    "has_currency_exposure",
    "has_quantity_optionality",
    "matches_classification",
    "validate_classification",
)


class DomainClassification(StrEnum):
    """High-level commercial/domain classification dimension (Section 6.2)."""

    FINANCIAL = "financial"
    PHYSICAL = "physical"
    COMMERCIAL = "commercial"
    INFRASTRUCTURE = "infrastructure"
    ENTITLEMENT = "entitlement"
    HYBRID = "hybrid"
    CUSTOM = "custom"


class TemporalStructure(StrEnum):
    """Temporal exposure profile of an instrument (Section 6.2)."""

    IMMEDIATE = "immediate"
    DATED = "dated"
    RECURRING = "recurring"
    PERPETUAL = "perpetual"


class ObservationStructure(StrEnum):
    """Observation dependency structure for price/payoff determination (Section 6.2)."""

    NONE = "none"
    TERMINAL = "terminal"
    PERIODIC = "periodic"
    PATH_DEPENDENT = "path_dependent"


_DELIVERY_SETTLEMENT_METHODS: frozenset[str] = frozenset(
    {"physical", "hybrid", "net_physical", "gross_physical", "in_kind", "optional"}
)
_PHYSICAL_ONLY_METHODS: frozenset[str] = frozenset(
    {"physical", "net_physical", "gross_physical", "in_kind"}
)
_QUANTITY_OPTIONALITY_TYPES: frozenset[str] = frozenset(
    {
        "quantity",
        "quantity_optionality",
        "quantity_swing",
        "swing",
        "volume_optionality",
        "take_or_pay",
        "make_up",
        "make_up_rights",
        "carry_forward",
        "tolerance_option",
        "min_max_quantity",
    }
)
_PATH_DEPENDENT_PAYOFF_HINTS: frozenset[str] = frozenset(
    {"asian", "average_price", "barrier", "lookback", "swing", "path_dependent", "accumulator", "cliquet"}
)
_NON_LINEAR_PAYOFF_HINTS: frozenset[str] = frozenset(
    {"option", "call", "put", "cap", "floor", "collar", "barrier", "digital", "binary", "asian", "swaption", "swing"}
)
_DERIVATIVE_INSTRUMENT_TYPES: frozenset[InstrumentType] = frozenset(
    {
        InstrumentType.FORWARD,
        InstrumentType.FUTURE,
        InstrumentType.SWAP,
        InstrumentType.OPTION,
        InstrumentType.SPREAD,
        InstrumentType.BASKET,
        InstrumentType.INDEX_LINKED,
        InstrumentType.STRUCTURED,
    }
)
_INFRASTRUCTURE_TYPES: frozenset[InstrumentType] = frozenset(
    {InstrumentType.STORAGE, InstrumentType.CAPACITY, InstrumentType.TRANSPORTATION}
)


def _coerce_enum_opt[E: Enum](value: E | str | None, enum_cls: type[E]) -> E | None:
    if value is None:
        return None
    if isinstance(value, enum_cls):
        return value
    if isinstance(value, Enum):
        return enum_cls(str(value.value).strip().lower())
    return enum_cls(str(value).strip().lower())


def _normalise_settlement_method(value: SettlementMethod | SettlementType | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, Enum):
        return str(value.value).strip().lower()
    return _text(str(value), "settlement_method").lower()


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentClassification:
    """Immutable orthogonal classification across commodity and instrument dimensions (Section 6.1)."""

    instrument_type: InstrumentType
    commodity_sector: CommoditySector | None = None
    commodity_group: str | None = None
    commodity_id: CommodityId | None = None
    market_type: MarketType | None = None
    underlying_type: UnderlyingType | None = None
    economic_structure: EconomicStructure | None = None
    quantity_type: QuantityType | None = None
    settlement_method: str | None = None
    clearing_type: ClearingType | None = None
    # Section 6.2 orthogonal dimensions
    domain: DomainClassification | None = None
    contract_structure: ContractStructure | None = None
    temporal_structure: TemporalStructure | None = None
    observation_structure: ObservationStructure | None = None
    # Explicit derived capability flags
    is_derivative: bool = False
    is_financial: bool = False
    is_physical: bool = False
    is_contingent: bool = False
    has_delivery_exposure: bool = False
    has_currency_exposure: bool = False
    has_quantity_optionality: bool = False
    tags: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        it = _coerce_enum_opt(self.instrument_type, InstrumentType)
        if it is None:
            raise ValueError("instrument_type is required on InstrumentClassification")
        object.__setattr__(self, "instrument_type", it)
        object.__setattr__(self, "commodity_sector", _coerce_enum_opt(self.commodity_sector, CommoditySector))
        object.__setattr__(self, "commodity_group", _opt_text(self.commodity_group, "commodity_group"))
        if self.commodity_id is not None:
            object.__setattr__(self, "commodity_id", CommodityId(self.commodity_id))
        object.__setattr__(self, "market_type", _coerce_enum_opt(self.market_type, MarketType))
        object.__setattr__(self, "underlying_type", _coerce_enum_opt(self.underlying_type, UnderlyingType))
        object.__setattr__(self, "economic_structure", _coerce_enum_opt(self.economic_structure, EconomicStructure))
        object.__setattr__(self, "quantity_type", _coerce_enum_opt(self.quantity_type, QuantityType))
        object.__setattr__(self, "settlement_method", _normalise_settlement_method(self.settlement_method))
        object.__setattr__(self, "clearing_type", _coerce_enum_opt(self.clearing_type, ClearingType))
        object.__setattr__(self, "domain", _coerce_enum_opt(self.domain, DomainClassification))
        object.__setattr__(self, "contract_structure", _coerce_enum_opt(self.contract_structure, ContractStructure))
        object.__setattr__(self, "temporal_structure", _coerce_enum_opt(self.temporal_structure, TemporalStructure))
        object.__setattr__(
            self,
            "observation_structure",
            _coerce_enum_opt(self.observation_structure, ObservationStructure),
        )
        for flag in (
            "is_derivative",
            "is_financial",
            "is_physical",
            "is_contingent",
            "has_delivery_exposure",
            "has_currency_exposure",
            "has_quantity_optionality",
        ):
            if not isinstance(getattr(self, flag), bool):
                raise TypeError(f"{flag} must be a bool")
        if isinstance(self.tags, (str, bytes)):
            raise TypeError("tags must be an iterable of strings")
        object.__setattr__(self, "tags", tuple(sorted({_text(str(t), "tag").lower() for t in self.tags})))

    def to_dict(self) -> dict[str, Any]:
        return {
            "instrument_type": self.instrument_type.value,
            "commodity_sector": self.commodity_sector.value if self.commodity_sector is not None else None,
            "commodity_group": self.commodity_group,
            "commodity_id": str(self.commodity_id) if self.commodity_id is not None else None,
            "market_type": self.market_type.value if self.market_type is not None else None,
            "underlying_type": self.underlying_type.value if self.underlying_type is not None else None,
            "economic_structure": self.economic_structure.value if self.economic_structure is not None else None,
            "quantity_type": self.quantity_type.value if self.quantity_type is not None else None,
            "settlement_method": self.settlement_method,
            "clearing_type": self.clearing_type.value if self.clearing_type is not None else None,
            "domain": self.domain.value if self.domain is not None else None,
            "contract_structure": self.contract_structure.value if self.contract_structure is not None else None,
            "temporal_structure": self.temporal_structure.value if self.temporal_structure is not None else None,
            "observation_structure": (
                self.observation_structure.value if self.observation_structure is not None else None
            ),
            "is_derivative": self.is_derivative,
            "is_financial": self.is_financial,
            "is_physical": self.is_physical,
            "is_contingent": self.is_contingent,
            "has_delivery_exposure": self.has_delivery_exposure,
            "has_currency_exposure": self.has_currency_exposure,
            "has_quantity_optionality": self.has_quantity_optionality,
            "tags": list(self.tags),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            instrument_type=InstrumentType(str(data["instrument_type"])),
            commodity_sector=data.get("commodity_sector"),
            commodity_group=data.get("commodity_group"),
            commodity_id=data.get("commodity_id"),
            market_type=data.get("market_type"),
            underlying_type=data.get("underlying_type"),
            economic_structure=data.get("economic_structure"),
            quantity_type=data.get("quantity_type"),
            settlement_method=data.get("settlement_method"),
            clearing_type=data.get("clearing_type"),
            domain=data.get("domain"),
            contract_structure=data.get("contract_structure"),
            temporal_structure=data.get("temporal_structure"),
            observation_structure=data.get("observation_structure"),
            is_derivative=bool(data.get("is_derivative", False)),
            is_financial=bool(data.get("is_financial", False)),
            is_physical=bool(data.get("is_physical", False)),
            is_contingent=bool(data.get("is_contingent", False)),
            has_delivery_exposure=bool(data.get("has_delivery_exposure", False)),
            has_currency_exposure=bool(data.get("has_currency_exposure", False)),
            has_quantity_optionality=bool(data.get("has_quantity_optionality", False)),
            tags=tuple(data.get("tags") or ()),
        )


# ---------------------------------------------------------------------------
# Explicit attribute-driven inference helpers (NEVER uses Python class name)
# ---------------------------------------------------------------------------


def _as_classification(
    target: BaseInstrument | InstrumentClassification,
    *,
    specification: Any = None,
) -> InstrumentClassification:
    if isinstance(target, InstrumentClassification):
        return target
    if isinstance(target, BaseInstrument):
        return get_classification(target, specification=specification)
    raise TypeError(f"Expected BaseInstrument or InstrumentClassification, got {type(target).__name__}")


def _extract_currencies(instrument: BaseInstrument) -> set[str]:
    currencies: set[str] = set()
    terms = instrument.get_terms()
    if terms.currency:
        currencies.add(terms.currency.upper())
    if terms.currency_terms is not None and hasattr(terms.currency_terms, "all_currencies"):
        currencies.update(terms.currency_terms.all_currencies)
    if terms.notional_definition is not None:
        currencies.add(terms.notional_definition.currency.upper())
    if terms.settlement_definition is not None and terms.settlement_definition.settlement_currency:
        currencies.add(terms.settlement_definition.settlement_currency.upper())
    for u in instrument.get_underlyings():
        if u.currency:
            currencies.add(u.currency.upper())
    for cf in instrument.get_cashflow_requirements():
        currencies.add(cf.currency.upper())
    for obs in instrument.get_required_observations():
        if obs.currency:
            currencies.add(obs.currency.upper())
    for leg in terms.legs:
        if leg.currency:
            currencies.add(leg.currency.upper())
    return currencies


def _detect_currency_exposure_from_instrument(
    instrument: BaseInstrument,
    *,
    base_currency: str | None = None,
) -> bool:
    currencies = _extract_currencies(instrument)
    if len(currencies) > 1:
        return True
    terms = instrument.get_terms()
    if terms.notional_definition is not None and terms.notional_definition.fx_rate is not None:
        return True
    for obs in instrument.get_required_observations():
        if "fx" in obs.observation_type or "currency" in obs.observation_type:
            return True
    if base_currency is not None:
        base = _text(base_currency, "base_currency").upper()
        if currencies and any(c != base for c in currencies):
            return True
    return False


def _detect_quantity_optionality_from_instrument(instrument: BaseInstrument) -> bool:
    terms = instrument.get_terms()
    for opt in terms.optionalities:
        if opt.optionality_type in _QUANTITY_OPTIONALITY_TYPES or "quantity" in opt.optionality_type or "swing" in opt.optionality_type:
            return True
    if terms.parameters.get("has_quantity_optionality") is True:
        return True
    for constraint in terms.constraints:
        if "swing" in constraint.constraint_type or "take_or_pay" in constraint.constraint_type:
            return True
    return False


def _infer_economic_structure(instrument: BaseInstrument) -> EconomicStructure:
    caps = instrument.get_capabilities()
    terms = instrument.get_terms()
    payoffs = instrument.get_payoff_requirements()
    param_es = terms.parameters.get("economic_structure")
    if param_es is not None:
        return _coerce_enum_opt(param_es, EconomicStructure)  # type: ignore[return-value]

    # Path-dependent takes precedence when explicitly indicated by payoff/observation attributes
    for p in payoffs:
        if any(h in p.payoff_type for h in _PATH_DEPENDENT_PAYOFF_HINTS):
            return EconomicStructure.PATH_DEPENDENT
        if p.parameters.get("path_dependent") is True:
            return EconomicStructure.PATH_DEPENDENT
    if terms.parameters.get("path_dependent") is True:
        return EconomicStructure.PATH_DEPENDENT

    # Non-linear or conditional
    if InstrumentCapability.NON_LINEAR in caps or instrument.get_instrument_type() is InstrumentType.OPTION:
        return EconomicStructure.NON_LINEAR
    if any(not p.is_linear or any(h in p.payoff_type for h in _NON_LINEAR_PAYOFF_HINTS) for p in payoffs):
        return EconomicStructure.NON_LINEAR
    if InstrumentCapability.CONTINGENT in caps or any(cf.is_contingent for cf in instrument.get_cashflow_requirements()):
        return EconomicStructure.CONDITIONAL
    if any(ob.is_contingent for ob in terms.obligations):
        return EconomicStructure.CONDITIONAL
    return EconomicStructure.LINEAR


def _infer_contract_structure(instrument: BaseInstrument) -> ContractStructure:
    caps = instrument.get_capabilities()
    terms = instrument.get_terms()
    if isinstance(instrument, CompositeInstrument) or InstrumentCapability.COMPOSITE in caps:
        return ContractStructure.COMPOSITE
    if (
        InstrumentCapability.MULTI_LEG in caps
        or len(terms.legs) > 1
        or instrument.get_instrument_type() in {InstrumentType.SWAP, InstrumentType.SPREAD, InstrumentType.BASKET}
    ):
        return ContractStructure.MULTI_LEG
    return ContractStructure.SINGLE_LEG


def _infer_observation_structure(instrument: BaseInstrument, econ: EconomicStructure) -> ObservationStructure:
    terms = instrument.get_terms()
    param_obs = terms.parameters.get("observation_structure")
    if param_obs is not None:
        return _coerce_enum_opt(param_obs, ObservationStructure)  # type: ignore[return-value]
    if econ is EconomicStructure.PATH_DEPENDENT:
        return ObservationStructure.PATH_DEPENDENT
    obs = instrument.get_required_observations()
    if not obs:
        return ObservationStructure.NONE
    if len(obs) > 1 or any(
        "average" in o.observation_type or "periodic" in o.observation_type or "daily" in o.observation_type
        for o in obs
    ):
        return ObservationStructure.PERIODIC
    return ObservationStructure.TERMINAL


def _infer_temporal_structure(instrument: BaseInstrument) -> TemporalStructure:
    terms = instrument.get_terms()
    param_temp = terms.parameters.get("temporal_structure")
    if param_temp is not None:
        return _coerce_enum_opt(param_temp, TemporalStructure)  # type: ignore[return-value]
    it = instrument.get_instrument_type()
    if it is InstrumentType.SPOT:
        return TemporalStructure.IMMEDIATE
    if it in {InstrumentType.SWAP, InstrumentType.STORAGE, InstrumentType.CAPACITY, InstrumentType.TRANSPORTATION}:
        return TemporalStructure.RECURRING
    if terms.effective_date is not None and terms.maturity_date is None and terms.parameters.get("perpetual") is True:
        return TemporalStructure.PERPETUAL
    return TemporalStructure.DATED


def _infer_quantity_type(instrument: BaseInstrument) -> QuantityType | None:
    terms = instrument.get_terms()
    param_qt = terms.parameters.get("quantity_type")
    if param_qt is not None:
        return _coerce_enum_opt(param_qt, QuantityType)
    qd = instrument.get_quantity_definition()
    if qd is None:
        return None
    if qd.basis:
        b = qd.basis.lower()
        if "rate" in b or "flow" in b or "daily" in b or "hourly" in b:
            return QuantityType.RATE_BASED
        if "profile" in b or "shaped" in b:
            return QuantityType.PROFILED
        if "variable" in b or "swing" in b:
            return QuantityType.VARIABLE
        if "formula" in b:
            return QuantityType.FORMULA_BASED
    if qd.multiplier is not None and qd.quantity is None:
        return QuantityType.INDEX_MULTIPLIER
    if _detect_quantity_optionality_from_instrument(instrument):
        return QuantityType.VARIABLE
    return QuantityType.FIXED


def _infer_domain(
    instrument: BaseInstrument,
    *,
    is_fin: bool,
    is_phys: bool,
) -> DomainClassification:
    terms = instrument.get_terms()
    param_dom = terms.parameters.get("domain")
    if param_dom is not None:
        return _coerce_enum_opt(param_dom, DomainClassification)  # type: ignore[return-value]
    caps = instrument.get_capabilities()
    it = instrument.get_instrument_type()
    if it in _INFRASTRUCTURE_TYPES or InstrumentCapability.SERVICE in caps:
        return DomainClassification.INFRASTRUCTURE
    if it is InstrumentType.ENTITLEMENT or InstrumentCapability.ENTITLEMENT in caps:
        return DomainClassification.ENTITLEMENT
    if terms.parameters.get("commercial_arrangement") in {"tolling", "procurement", "offtake"}:
        return DomainClassification.COMMERCIAL
    if is_fin and is_phys:
        return DomainClassification.HYBRID
    if is_phys:
        return DomainClassification.PHYSICAL
    if is_fin:
        return DomainClassification.FINANCIAL
    if it is InstrumentType.CUSTOM:
        return DomainClassification.CUSTOM
    return DomainClassification.FINANCIAL


# ---------------------------------------------------------------------------
# Section 6.3 — Required public functions
# ---------------------------------------------------------------------------


def classify_instrument(
    instrument: BaseInstrument,
    *,
    specification: Any = None,
    commodity_sector: CommoditySector | str | None = None,
    commodity_group: str | None = None,
    market_type: MarketType | str | None = None,
    clearing_type: ClearingType | str | None = None,
    temporal_structure: TemporalStructure | str | None = None,
    observation_structure: ObservationStructure | str | None = None,
) -> InstrumentClassification:
    """Derive an orthogonal :class:`InstrumentClassification` strictly from explicit attributes."""
    if not isinstance(instrument, BaseInstrument):
        raise TypeError("instrument must be a BaseInstrument instance")

    it = instrument.get_instrument_type()
    caps = instrument.get_capabilities()
    terms = instrument.get_terms()
    underlyings = instrument.get_underlyings()
    sett = instrument.get_settlement_definition()

    # Commodity identity & sector
    comm_id: CommodityId | None = None
    for u in underlyings:
        if u.commodity_id is not None:
            comm_id = u.commodity_id
            break
    if comm_id is None and terms.quantity_definition is not None and terms.quantity_definition.commodity_id is not None:
        comm_id = terms.quantity_definition.commodity_id
    if comm_id is None and specification is not None and getattr(specification, "commodity_id", None) is not None:
        comm_id = CommodityId(str(specification.commodity_id))
    if comm_id is None and terms.parameters.get("commodity_id") is not None:
        comm_id = CommodityId(str(terms.parameters["commodity_id"]))

    eff_sector = (
        commodity_sector
        or (getattr(specification, "commodity_sector", None) if specification is not None else None)
        or terms.parameters.get("commodity_sector")
    )
    eff_group = commodity_group or terms.parameters.get("commodity_group")
    if comm_id is not None and (eff_sector is None or eff_group is None):
        try:
            memberships = DEFAULT_COMMODITY_TAXONOMY.get(comm_id).memberships
        except KeyError:
            memberships = ()
        matches = [m for m in memberships if eff_sector in (None, m.sector)
                   and eff_group in (None, m.group_id)]
        if len(matches) == 1:
            eff_sector, eff_group = matches[0].sector, matches[0].group_id
    eff_market = (
        market_type
        or (getattr(specification, "market_type", None) if specification is not None else None)
        or terms.parameters.get("market_type")
    )
    eff_clearing = clearing_type or terms.parameters.get("clearing_type")
    if eff_clearing is None and eff_market is not None:
        m = _coerce_enum_opt(eff_market, MarketType)
        if m is MarketType.EXCHANGE:
            eff_clearing = ClearingType.CENTRALLY_CLEARED
        elif m is MarketType.OTC:
            eff_clearing = ClearingType.BILATERAL

    und_type: UnderlyingType | None = underlyings[0].underlying_type if underlyings else None
    sett_method = sett.settlement_method if sett is not None else None
    if sett_method is None and specification is not None:
        spec_sett = getattr(specification, "settlement", None)
        if isinstance(spec_sett, Mapping):
            sett_method = spec_sett.get("settlement_method") or spec_sett.get("settlement_type")
        elif spec_sett is not None:
            sett_method = getattr(spec_sett, "settlement_method", None) or getattr(spec_sett, "settlement_type", None)
    sett_method_norm = _normalise_settlement_method(sett_method)

    econ = _infer_economic_structure(instrument)
    contract_struct = _infer_contract_structure(instrument)
    temp_struct = (
        _coerce_enum_opt(temporal_structure, TemporalStructure)
        if temporal_structure is not None
        else _infer_temporal_structure(instrument)
    )
    obs_struct = (
        _coerce_enum_opt(observation_structure, ObservationStructure)
        if observation_structure is not None
        else _infer_observation_structure(instrument, econ)
    )
    qty_type = _infer_quantity_type(instrument)

    # Boolean dimensions derived purely from explicit attributes/capabilities
    deriv_flag = (
        InstrumentCapability.DERIVATIVE in caps
        or (bool(underlyings) and it in _DERIVATIVE_INSTRUMENT_TYPES)
    )
    phys_flag = (
        InstrumentCapability.PHYSICAL in caps
        or InstrumentCapability.DELIVERABLE in caps
        or it is InstrumentType.PHYSICAL
        or (sett_method_norm in _PHYSICAL_ONLY_METHODS)
        or (sett is not None and sett.delivery_mechanism is not None)
    )
    fin_flag = (
        InstrumentCapability.FINANCIAL in caps
        or it in {InstrumentType.FUTURE, InstrumentType.SWAP, InstrumentType.OPTION, InstrumentType.FINANCING, InstrumentType.INSURANCE}
        or (sett_method_norm in {"cash", "net_cash", "gross_cash"})
    )
    contingent_flag = (
        InstrumentCapability.CONTINGENT in caps
        or econ in {EconomicStructure.CONDITIONAL, EconomicStructure.NON_LINEAR}
        or it in {InstrumentType.OPTION, InstrumentType.INSURANCE}
        or bool(terms.optionalities)
        or any(cf.is_contingent for cf in instrument.get_cashflow_requirements())
        or any(ob.is_contingent for ob in terms.obligations)
    )
    delivery_flag = (
        phys_flag
        or (sett_method_norm in _DELIVERY_SETTLEMENT_METHODS)
        or any(ob.obligation_type in {"physical", "physical_delivery", "entitlement"} for ob in terms.obligations)
    )
    currency_flag = _detect_currency_exposure_from_instrument(instrument)
    qty_opt_flag = _detect_quantity_optionality_from_instrument(instrument)
    domain = _infer_domain(instrument, is_fin=fin_flag, is_phys=phys_flag)

    tags: set[str] = set()
    if instrument.metadata is not None:
        tags.update(instrument.metadata.tags)
    if terms.parameters.get("commercial_arrangement"):
        tags.add(str(terms.parameters["commercial_arrangement"]).lower())

    return InstrumentClassification(
        instrument_type=it,
        commodity_sector=eff_sector,
        commodity_group=str(eff_group) if eff_group is not None else None,
        commodity_id=comm_id,
        market_type=eff_market,
        underlying_type=und_type,
        economic_structure=econ,
        quantity_type=qty_type,
        settlement_method=sett_method_norm,
        clearing_type=eff_clearing,
        domain=domain,
        contract_structure=contract_struct,
        temporal_structure=temp_struct,
        observation_structure=obs_struct,
        is_derivative=deriv_flag,
        is_financial=fin_flag,
        is_physical=phys_flag,
        is_contingent=contingent_flag,
        has_delivery_exposure=delivery_flag,
        has_currency_exposure=currency_flag,
        has_quantity_optionality=qty_opt_flag,
        tags=tuple(sorted(tags)),
    )


def get_classification(
    instrument: BaseInstrument,
    *,
    specification: Any = None,
) -> InstrumentClassification:
    """Return an instrument's explicit classification if attached, otherwise derive it."""
    if not isinstance(instrument, BaseInstrument):
        raise TypeError("instrument must be a BaseInstrument instance")
    explicit = getattr(instrument, "classification", None)
    if isinstance(explicit, InstrumentClassification):
        return explicit
    param_cls = instrument.get_terms().parameters.get("classification")
    if isinstance(param_cls, InstrumentClassification):
        return param_cls
    return classify_instrument(instrument, specification=specification)


def is_derivative(target: BaseInstrument | InstrumentClassification) -> bool:
    return _as_classification(target).is_derivative


def is_financial(target: BaseInstrument | InstrumentClassification) -> bool:
    return _as_classification(target).is_financial


def is_physical(target: BaseInstrument | InstrumentClassification) -> bool:
    return _as_classification(target).is_physical


def is_linear(target: BaseInstrument | InstrumentClassification) -> bool:
    cls = _as_classification(target)
    return cls.economic_structure is EconomicStructure.LINEAR


def is_non_linear(target: BaseInstrument | InstrumentClassification) -> bool:
    cls = _as_classification(target)
    return cls.economic_structure in {
        EconomicStructure.NON_LINEAR,
        EconomicStructure.PATH_DEPENDENT,
    }


def is_multi_leg(target: BaseInstrument | InstrumentClassification) -> bool:
    cls = _as_classification(target)
    return cls.contract_structure in {ContractStructure.MULTI_LEG, ContractStructure.COMPOSITE}


def is_path_dependent(target: BaseInstrument | InstrumentClassification) -> bool:
    cls = _as_classification(target)
    return (
        cls.economic_structure is EconomicStructure.PATH_DEPENDENT
        or cls.observation_structure is ObservationStructure.PATH_DEPENDENT
    )


def is_contingent(target: BaseInstrument | InstrumentClassification) -> bool:
    cls = _as_classification(target)
    return cls.is_contingent or cls.economic_structure is EconomicStructure.CONDITIONAL


def has_delivery_exposure(target: BaseInstrument | InstrumentClassification) -> bool:
    return _as_classification(target).has_delivery_exposure


def has_currency_exposure(
    target: BaseInstrument | InstrumentClassification,
    *,
    base_currency: str | None = None,
) -> bool:
    if isinstance(target, BaseInstrument):
        return _detect_currency_exposure_from_instrument(target, base_currency=base_currency)
    if isinstance(target, InstrumentClassification):
        return target.has_currency_exposure
    raise TypeError(f"Expected BaseInstrument or InstrumentClassification, got {type(target).__name__}")


def has_quantity_optionality(target: BaseInstrument | InstrumentClassification) -> bool:
    return _as_classification(target).has_quantity_optionality


def _value_matches(actual: Any, expected: Any) -> bool:
    if expected is None:
        return True
    if isinstance(expected, Collection) and not isinstance(expected, (str, bytes, Mapping)):
        return any(_value_matches(actual, item) for item in expected)
    if isinstance(actual, Enum) and isinstance(expected, Enum):
        return actual.value == expected.value
    if isinstance(actual, Enum) and isinstance(expected, str):
        return actual.value.lower() == expected.strip().lower()
    if isinstance(actual, str) and isinstance(expected, Enum):
        return actual.strip().lower() == str(expected.value).lower()
    if isinstance(actual, str) and isinstance(expected, str):
        return actual.strip().lower() == expected.strip().lower()
    return actual == expected


def matches_classification(
    target: BaseInstrument | InstrumentClassification,
    criteria: InstrumentClassification | Mapping[str, Any] | None = None,
    **filters: Any,
) -> bool:
    """Return True if ``target`` satisfies every specified classification dimension filter."""
    cls = _as_classification(target)
    checks: dict[str, Any] = {}
    if isinstance(criteria, InstrumentClassification):
        for field_name in (
            "instrument_type",
            "commodity_sector",
            "commodity_group",
            "commodity_id",
            "market_type",
            "underlying_type",
            "economic_structure",
            "quantity_type",
            "settlement_method",
            "clearing_type",
            "domain",
            "contract_structure",
            "temporal_structure",
            "observation_structure",
        ):
            val = getattr(criteria, field_name)
            if val is not None:
                checks[field_name] = val
    elif isinstance(criteria, Mapping):
        checks.update(criteria)
    elif criteria is not None:
        raise TypeError("criteria must be an InstrumentClassification, Mapping, or None")
    checks.update(filters)

    for key, expected in checks.items():
        if key == "tags":
            if expected is None:
                continue
            req_tags = {str(t).strip().lower() for t in (expected if not isinstance(expected, str) else (expected,))}
            if not req_tags.issubset(set(cls.tags)):
                return False
            continue
        if not hasattr(cls, key):
            raise ValueError(f"Unknown classification filter attribute {key!r}")
        if not _value_matches(getattr(cls, key), expected):
            return False
    return True


def validate_classification(
    classification: InstrumentClassification,
    *,
    instrument: BaseInstrument | None = None,
) -> InstrumentValidationResult:
    """Validate internal coherence of ``classification`` and consistency with ``instrument`` if supplied."""
    if not isinstance(classification, InstrumentClassification):
        raise TypeError("classification must be an InstrumentClassification")

    issues: list[InstrumentValidationIssue] = []
    iid = instrument.instrument_id if instrument is not None else None

    if classification.instrument_type is InstrumentType.OPTION and classification.economic_structure is EconomicStructure.LINEAR:
        issues.append(
            InstrumentValidationIssue(
                code="CLS_OPTION_LINEAR",
                severity=ValidationSeverity.ERROR,
                message="Option instruments cannot have LINEAR economic_structure",
                field_path="economic_structure",
                instrument_id=iid,
            )
        )

    if (
        classification.settlement_method in _PHYSICAL_ONLY_METHODS
        and not classification.has_delivery_exposure
    ):
        issues.append(
            InstrumentValidationIssue(
                code="CLS_PHYSICAL_WITHOUT_DELIVERY",
                severity=ValidationSeverity.ERROR,
                message="Physical settlement method requires has_delivery_exposure=True",
                field_path="has_delivery_exposure",
                instrument_id=iid,
            )
        )

    if (
        classification.market_type is MarketType.EXCHANGE
        and classification.clearing_type is ClearingType.BILATERAL
    ):
        issues.append(
            InstrumentValidationIssue(
                code="CLS_EXCHANGE_BILATERAL_WARNING",
                severity=ValidationSeverity.WARNING,
                message="Exchange-traded instruments are typically centrally cleared rather than bilateral",
                field_path="clearing_type",
                instrument_id=iid,
            )
        )

    if (
        classification.economic_structure is EconomicStructure.PATH_DEPENDENT
        and classification.observation_structure is ObservationStructure.NONE
    ):
        issues.append(
            InstrumentValidationIssue(
                code="CLS_PATH_WITHOUT_OBSERVATION",
                severity=ValidationSeverity.ERROR,
                message="Path-dependent economic structure cannot have ObservationStructure.NONE",
                field_path="observation_structure",
                instrument_id=iid,
            )
        )

    if instrument is not None:
        if classification.instrument_type != instrument.get_instrument_type():
            issues.append(
                InstrumentValidationIssue(
                    code="CLS_TYPE_MISMATCH",
                    severity=ValidationSeverity.ERROR,
                    message=(
                        f"Classification instrument_type {classification.instrument_type.value!r} does not match "
                        f"instrument {instrument.get_instrument_type().value!r}"
                    ),
                    field_path="instrument_type",
                    instrument_id=iid,
                )
            )
        if classification.is_derivative and not instrument.get_underlyings():
            issues.append(
                InstrumentValidationIssue(
                    code="CLS_DERIVATIVE_NO_UNDERLYING",
                    severity=ValidationSeverity.ERROR,
                    message="Classification marks instrument as derivative but instrument declares no underlyings",
                    field_path="is_derivative",
                    instrument_id=iid,
                )
            )

    has_errors = any(i.severity is ValidationSeverity.ERROR for i in issues)
    return InstrumentValidationResult(
        is_valid=not has_errors,
        issues=tuple(issues),
        instrument_id=iid,
    )
