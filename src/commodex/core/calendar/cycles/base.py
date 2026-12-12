"""Core ContractCycle, ContractListing specifications and packaged cycle registry."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime
from importlib.resources import files
from threading import RLock
from typing import Any

from ..enums import CalendarStatus, TenorType, VerificationStatus
from ..exceptions import (
    ConflictingListingRuleError,
    InvalidCycleError,
    UnknownCycleError,
)
from ..prompts.enums import TenorClassification
from ..tenors import SeasonDefinition
from ..types import CalendarProvenance, UTCTimestamp
from .enums import CycleType, ListingHorizonType, ListingStatus
from .listing_rules import (
    AnnualCycleRule,
    ConsecutiveDayRule,
    ConsecutiveMonthRule,
    ConsecutiveWeekRule,
    DeferredListingRule,
    DelistingRule,
    EligibleMonthRule,
    ExclusionRule,
    HybridListingRule,
    ListingRule,
    MaximumMaturityRule,
    QuarterlyCycleRule,
    RollingHorizonRule,
    SeasonalCycleRule,
    SerialListingRule,
    SuspensionRule,
)


def _str_req(val: Any, label: str) -> str:
    if type(val) is not str or not val.strip():
        raise InvalidCycleError(f"{label} must be a non-empty string.")
    return val.strip()


@dataclass(frozen=True, slots=True)
class ContractCycle:
    """Product-specific contract listing cycle, eligible months, rules, and validity."""

    cycle_id: str
    product_id: str
    exchange_id: str
    venue_id: str | None
    tenor_type: TenorType | TenorClassification
    cycle_type: CycleType
    eligible_months: frozenset[int]
    listing_rules: tuple[ListingRule, ...]
    exclusion_rules: tuple[ExclusionRule | SuspensionRule | DelistingRule, ...]
    calendar_id: str
    effective_from: date
    effective_to: date | None
    version: str
    provenance: CalendarProvenance
    maximum_prompt_months: int | None = None
    lme_daily_months: int = 3
    lme_weekly_months: int = 6
    season_definitions: tuple[SeasonDefinition, ...] = ()
    status: CalendarStatus = CalendarStatus.CONFIRMED
    _month_mask: int = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "cycle_id", _str_req(self.cycle_id, "cycle_id"))
        object.__setattr__(self, "product_id", _str_req(self.product_id, "product_id"))
        object.__setattr__(
            self, "exchange_id", _str_req(self.exchange_id, "exchange_id")
        )
        if self.venue_id is not None:
            object.__setattr__(self, "venue_id", _str_req(self.venue_id, "venue_id"))
        tt = self.tenor_type
        if isinstance(tt, (TenorType, TenorClassification)):
            pass
        elif isinstance(tt, str):
            try:
                tt = TenorType.from_wire(tt)
            except ValueError:
                tt = TenorClassification.from_wire(tt)
        else:
            raise InvalidCycleError(
                "tenor_type must be TenorType or TenorClassification."
            )
        object.__setattr__(self, "tenor_type", tt)
        object.__setattr__(self, "cycle_type", CycleType.from_wire(self.cycle_type))
        months = frozenset(self.eligible_months)
        if any(type(m) is not int or not 1 <= m <= 12 for m in months):
            raise InvalidCycleError(
                "eligible_months must only contain integers in 1..12."
            )
        object.__setattr__(self, "eligible_months", months)
        rules = tuple(self.listing_rules)
        if any(not isinstance(r, ListingRule) for r in rules):
            raise InvalidCycleError("listing_rules must contain ListingRule instances.")
        object.__setattr__(self, "listing_rules", rules)
        excl = tuple(self.exclusion_rules)
        if any(
            not isinstance(r, (ExclusionRule, SuspensionRule, DelistingRule))
            for r in excl
        ):
            raise InvalidCycleError(
                "exclusion_rules must contain ExclusionRule/SuspensionRule/DelistingRule instances."
            )
        object.__setattr__(self, "exclusion_rules", excl)
        object.__setattr__(
            self, "calendar_id", _str_req(self.calendar_id, "calendar_id")
        )
        if type(self.effective_from) is not date:
            raise InvalidCycleError("effective_from must be exact datetime.date.")
        if self.effective_to is not None and (
            type(self.effective_to) is not date
            or self.effective_to <= self.effective_from
        ):
            raise InvalidCycleError(
                "effective_to must be exact date strictly after effective_from."
            )
        object.__setattr__(self, "version", _str_req(self.version, "version"))
        if not isinstance(self.provenance, CalendarProvenance):
            raise InvalidCycleError(
                "ContractCycle.provenance must be a CalendarProvenance."
            )
        object.__setattr__(self, "status", CalendarStatus.from_wire(self.status))
        if self.maximum_prompt_months is not None and (
            type(self.maximum_prompt_months) is not int
            or self.maximum_prompt_months <= 0
        ):
            raise InvalidCycleError("maximum_prompt_months must be a positive int.")

        # Validate absence of conflicting explicit exclusion on explicitly required months
        excluded_all_months: set[int] = set()
        for ex in excl:
            if (
                isinstance(ex, ExclusionRule)
                and ex.effective_from is None
                and ex.effective_to is None
            ):
                excluded_all_months.update(ex.excluded_months)
        effective_mask_months = months - excluded_all_months
        for lr in rules:
            if (
                isinstance(lr, EligibleMonthRule)
                and lr.months
                and not (lr.months & effective_mask_months)
            ) and months:
                raise ConflictingListingRuleError(
                    "ExclusionRule eliminates all months required by EligibleMonthRule."
                )
        mask = 0
        for m in effective_mask_months:
            mask |= 1 << (m - 1)
        object.__setattr__(self, "_month_mask", mask)

    def is_month_eligible(self, month: int) -> bool:
        if type(month) is not int or not 1 <= month <= 12:
            return False
        return bool(self._month_mask & (1 << (month - 1)))


@dataclass(frozen=True, slots=True)
class ContractListing:
    """Point-in-time listing record for a single maturity tenor under a :class:`ContractCycle`."""

    listing_id: str
    product_id: str
    exchange_id: str
    tenor: Any
    first_listing_at: UTCTimestamp | datetime | None
    first_trade_at: UTCTimestamp | datetime | None
    last_trade_at: UTCTimestamp | datetime | None
    status: ListingStatus
    listing_rule_id: str | None
    cycle_version: str
    as_of: UTCTimestamp | datetime | None
    is_projected: bool
    provenance: tuple[CalendarProvenance, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "listing_id", _str_req(self.listing_id, "listing_id"))
        object.__setattr__(self, "product_id", _str_req(self.product_id, "product_id"))
        object.__setattr__(
            self, "exchange_id", _str_req(self.exchange_id, "exchange_id")
        )
        object.__setattr__(self, "status", ListingStatus.from_wire(self.status))
        object.__setattr__(
            self, "cycle_version", _str_req(self.cycle_version, "cycle_version")
        )
        if type(self.is_projected) is not bool:
            raise InvalidCycleError("is_projected must be bool.")
        for attr in ("first_listing_at", "first_trade_at", "last_trade_at", "as_of"):
            val = getattr(self, attr)
            if val is not None and not isinstance(val, UTCTimestamp):
                object.__setattr__(self, attr, UTCTimestamp(val))
        provs = tuple(self.provenance)
        if any(not isinstance(p, CalendarProvenance) for p in provs):
            raise InvalidCycleError(
                "ContractListing.provenance must contain CalendarProvenance items."
            )
        object.__setattr__(self, "provenance", provs)


def _rule_from_dict(payload: dict[str, Any]) -> ListingRule:
    rtype = str(payload.get("type", "")).strip().lower()
    rid = payload.get("rule_id")
    if rtype in {"rolling_eligible_contracts", "rolling_horizon"}:
        return RollingHorizonRule(
            horizon_type=ListingHorizonType.from_wire(
                payload.get("horizon_type", "eligible_contracts")
            ),
            count=payload.get("count"),
            years=payload.get("years"),
            months=payload.get("months"),
            days=payload.get("days"),
            rule_id=rid,
        )
    if rtype == "consecutive_month":
        return ConsecutiveMonthRule(
            count=int(payload["count"]),
            include_current=bool(payload.get("include_current", True)),
            rule_id=rid,
        )
    if rtype == "consecutive_day":
        return ConsecutiveDayRule(
            count=int(payload["count"]),
            business_days_only=bool(payload.get("business_days_only", True)),
            rule_id=rid,
        )
    if rtype == "consecutive_week":
        return ConsecutiveWeekRule(count=int(payload["count"]), rule_id=rid)
    if rtype == "serial":
        return SerialListingRule(
            count=int(payload["count"]),
            include_current=bool(payload.get("include_current", True)),
            rule_id=rid,
        )
    if rtype == "deferred":
        return DeferredListingRule(
            months=frozenset(payload["months"]),
            horizon_years=payload.get("horizon_years"),
            count=payload.get("count"),
            after_month_offset=int(payload.get("after_month_offset", 0)),
            rule_id=rid,
        )
    if rtype == "quarterly":
        return QuarterlyCycleRule(
            months=frozenset(payload.get("months", (3, 6, 9, 12))),
            years=payload.get("years"),
            count=payload.get("count"),
            rule_id=rid,
        )
    if rtype == "annual":
        return AnnualCycleRule(
            months=frozenset(payload.get("months", (12,))),
            years=payload.get("years"),
            count=payload.get("count"),
            rule_id=rid,
        )
    if rtype == "seasonal":
        return SeasonalCycleRule(
            seasons=tuple(payload.get("seasons", ("SUMMER", "WINTER"))),
            count=payload.get("count"),
            years=payload.get("years"),
            rule_id=rid,
        )
    if rtype == "hybrid":
        return HybridListingRule(
            rules=tuple(_rule_from_dict(r) for r in payload["rules"]), rule_id=rid
        )
    if rtype == "eligible_months":
        return EligibleMonthRule(
            months=frozenset(payload["months"]), count=payload.get("count"), rule_id=rid
        )
    if rtype == "maximum_maturity":
        return MaximumMaturityRule(
            max_months=payload.get("max_months"),
            max_days=payload.get("max_days"),
            terminal_date=date.fromisoformat(payload["terminal_date"])
            if payload.get("terminal_date")
            else None,
            rule_id=rid,
        )
    raise InvalidCycleError(f"Unsupported reference-data listing rule type {rtype!r}.")


def cycle_from_dict(payload: dict[str, Any]) -> ContractCycle:
    ver_status = VerificationStatus.from_wire(
        payload.get("verification_status", "unverified")
    )
    pub_raw = payload.get("published_at")
    pub_ts = UTCTimestamp.from_iso(pub_raw) if isinstance(pub_raw, str) else pub_raw
    cal_status = CalendarStatus.from_wire(
        payload.get(
            "status",
            "confirmed" if ver_status != VerificationStatus.UNVERIFIED else "projected",
        )
    )
    prov = CalendarProvenance(
        source=payload.get(
            "source", f"COMMODEX.REFERENCE:{payload.get('cycle_id', 'UNKNOWN')}"
        ),
        source_url=payload.get("source_url"),
        source_version=str(payload.get("version", "1.0")),
        published_at=pub_ts,
        status=cal_status,
        verification_status=ver_status,
    )
    eff_from = date.fromisoformat(payload.get("effective_from", "1900-01-01"))
    eff_to = (
        date.fromisoformat(payload["effective_to"])
        if payload.get("effective_to")
        else None
    )
    rules = tuple(_rule_from_dict(r) for r in payload.get("listing_rules", ()))
    excl = tuple(
        ExclusionRule(
            excluded_months=frozenset(e.get("excluded_months", ())),
            reason=e.get("reason", "excluded"),
        )
        for e in payload.get("exclusion_rules", ())
    )
    return ContractCycle(
        cycle_id=payload["cycle_id"],
        product_id=payload["product_id"],
        exchange_id=payload.get("exchange_id", "EXCHANGE.GENERIC"),
        venue_id=payload.get("venue_id"),
        tenor_type=payload.get("tenor_type", "monthly"),
        cycle_type=CycleType.from_wire(payload.get("cycle_type", "custom_monthly")),
        eligible_months=frozenset(payload.get("eligible_months", ())),
        listing_rules=rules,
        exclusion_rules=excl,
        calendar_id=payload.get("calendar_id", "BUSINESS.UTC"),
        effective_from=eff_from,
        effective_to=eff_to,
        version=str(payload.get("version", "1.0")),
        provenance=prov,
        maximum_prompt_months=payload.get("maximum_prompt_months"),
        lme_daily_months=int(payload.get("lme_daily_months", 3)),
        lme_weekly_months=int(payload.get("lme_weekly_months", 6)),
        status=cal_status,
    )


class ContractCycleRegistry:
    """Thread-safe explicit registry storing versioned commodity ContractCycle specs."""

    def __init__(self, *, load_defaults: bool = False) -> None:
        self._lock = RLock()
        self._cycles: list[ContractCycle] = []
        self._aliases: dict[tuple[str, str], str] = {}
        if load_defaults:
            self._load_packaged_reference_data()

    def _load_packaged_reference_data(self) -> None:
        base = files("commodex.core.calendar").joinpath(
            "reference_data", "contract_cycles"
        )
        for rel in (
            "cme/agriculture.json",
            "cme/energy.json",
            "cme/metals.json",
            "ice/energy.json",
            "ice/softs.json",
            "ice/environmental.json",
            "lme/prompt_rules.json",
            "energy/cycles.json",
            "metals/cycles.json",
            "agriculture/cycles.json",
            "industrial/cycles.json",
            "environmental/cycles.json",
            "electricity/cycles.json",
            "freight/cycles.json",
        ):
            parts = rel.split("/")
            node = base.joinpath(*parts)
            try:
                raw = node.read_text(encoding="utf-8")
            except (FileNotFoundError, OSError):
                continue
            data = json.loads(raw)
            for item in data.get("cycles", ()):
                c = cycle_from_dict(item)
                self.register_contract_cycle(c, overwrite=True)
                for code in item.get("product_codes", ()):
                    self._aliases[(c.exchange_id.upper(), str(code).upper())] = (
                        c.cycle_id
                    )
                    if "." in c.exchange_id:
                        self._aliases[
                            (c.exchange_id.split(".")[-1].upper(), str(code).upper())
                        ] = c.cycle_id

    def register_contract_cycle(
        self, cycle: ContractCycle, *, overwrite: bool = False
    ) -> ContractCycle:
        if not isinstance(cycle, ContractCycle):
            raise InvalidCycleError("Expected a ContractCycle instance.")
        with self._lock:
            key = (cycle.cycle_id, cycle.version)
            if not overwrite and any(
                (c.cycle_id, c.version) == key for c in self._cycles
            ):
                raise InvalidCycleError(f"Duplicate cycle registration {key}.")
            self._cycles = [c for c in self._cycles if (c.cycle_id, c.version) != key]
            self._cycles.append(cycle)
            self._aliases[(cycle.exchange_id.upper(), cycle.product_id.upper())] = (
                cycle.cycle_id
            )
            if "." in cycle.exchange_id:
                self._aliases[
                    (cycle.exchange_id.split(".")[-1].upper(), cycle.product_id.upper())
                ] = cycle.cycle_id
            return cycle

    def list_cycles(self) -> tuple[ContractCycle, ...]:
        with self._lock:
            return tuple(self._cycles)

    def get_contract_cycle(
        self,
        cycle_id: str | None = None,
        *,
        exchange: str | None = None,
        product: str | None = None,
        version: str | None = None,
        as_of: datetime | UTCTimestamp | None = None,
        effective_date: date | None = None,
    ) -> ContractCycle:
        cutoff = (
            None
            if as_of is None
            else (as_of if isinstance(as_of, UTCTimestamp) else UTCTimestamp(as_of))
        )
        with self._lock:
            target_id = cycle_id
            if target_id is None and product is not None:
                prod_u = product.strip().upper()
                if exchange is not None:
                    ex_u = exchange.strip().upper()
                    target_id = self._aliases.get((ex_u, prod_u)) or self._aliases.get(
                        (f"EXCHANGE.{ex_u}", prod_u)
                    )
                    if target_id is None:
                        target_id = self._aliases.get((ex_u, f"{ex_u}.{prod_u}"))
                matches = [
                    c
                    for c in self._cycles
                    if (
                        (
                            target_id is not None
                            and c.cycle_id.upper() == target_id.upper()
                        )
                        or (
                            c.product_id.upper() == prod_u
                            or (
                                exchange is not None
                                and c.product_id.upper()
                                == f"{exchange.strip().upper()}.{prod_u}"
                            )
                        )
                    )
                    and (
                        exchange is None
                        or c.exchange_id.upper() == exchange.strip().upper()
                        or c.exchange_id.upper()
                        == f"EXCHANGE.{exchange.strip().upper()}"
                        or c.exchange_id.split(".")[-1].upper()
                        == exchange.strip().upper()
                    )
                ]
            elif target_id is not None:
                matches = [
                    c
                    for c in self._cycles
                    if c.cycle_id.upper() == target_id.strip().upper()
                ]
            else:
                raise UnknownCycleError(
                    "Supply cycle_id or (exchange, product) selector."
                )

            if version is not None:
                matches = [c for c in matches if c.version == version]
            if effective_date is not None:
                matches = [
                    c
                    for c in matches
                    if c.effective_from <= effective_date
                    and (c.effective_to is None or effective_date < c.effective_to)
                ]
            if cutoff is not None:
                matches = [
                    c
                    for c in matches
                    if (
                        c.provenance.published_at is None
                        or c.provenance.published_at <= cutoff
                    )
                    and c.status != CalendarStatus.WITHDRAWN
                ]
            else:
                matches = [c for c in matches if c.status != CalendarStatus.WITHDRAWN]

            if not matches:
                raise UnknownCycleError(
                    f"No ContractCycle found for cycle_id={cycle_id!r}, exchange={exchange!r}, product={product!r}, as_of={as_of!r}."
                )
            matches.sort(
                key=lambda c: (
                    c.effective_from,
                    c.provenance.published_at.value
                    if c.provenance.published_at
                    else datetime.min.replace(
                        tzinfo=cutoff.value.tzinfo if cutoff else None
                    ),
                    c.version,
                )
            )
            return matches[-1]


_DEFAULT_REGISTRY: ContractCycleRegistry | None = None
_DEFAULT_REGISTRY_LOCK = RLock()


def default_cycle_registry() -> ContractCycleRegistry:
    global _DEFAULT_REGISTRY
    with _DEFAULT_REGISTRY_LOCK:
        if _DEFAULT_REGISTRY is None:
            _DEFAULT_REGISTRY = ContractCycleRegistry(load_defaults=True)
        return _DEFAULT_REGISTRY


def register_contract_cycle(
    cycle: ContractCycle,
    *,
    registry: ContractCycleRegistry | None = None,
    overwrite: bool = False,
) -> ContractCycle:
    reg = default_cycle_registry() if registry is None else registry
    return reg.register_contract_cycle(cycle, overwrite=overwrite)


def get_contract_cycle(
    cycle_id: str | None = None,
    *,
    exchange: str | None = None,
    product: str | None = None,
    version: str | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    effective_date: date | None = None,
    registry: ContractCycleRegistry | None = None,
) -> ContractCycle:
    reg = default_cycle_registry() if registry is None else registry
    return reg.get_contract_cycle(
        cycle_id,
        exchange=exchange,
        product=product,
        version=version,
        as_of=as_of,
        effective_date=effective_date,
    )


def get_cycle_coverage(
    cycle: ContractCycle | str, *, registry: ContractCycleRegistry | None = None
) -> dict[str, Any]:
    obj = (
        cycle
        if isinstance(cycle, ContractCycle)
        else get_contract_cycle(cycle, registry=registry)
    )
    return {
        "cycle_id": obj.cycle_id,
        "product_id": obj.product_id,
        "exchange_id": obj.exchange_id,
        "cycle_type": obj.cycle_type.value,
        "tenor_type": obj.tenor_type.value,
        "eligible_months": sorted(obj.eligible_months),
        "effective_from": obj.effective_from,
        "effective_to": obj.effective_to,
        "version": obj.version,
        "verification_status": obj.provenance.verification_status.value,
        "status": obj.status.value,
        "maximum_prompt_months": obj.maximum_prompt_months,
    }


__all__ = (
    "ContractCycle",
    "ContractCycleRegistry",
    "ContractListing",
    "cycle_from_dict",
    "default_cycle_registry",
    "get_contract_cycle",
    "get_cycle_coverage",
    "register_contract_cycle",
)
