"""Core ContractCycle, ContractListing specifications and packaged cycle registry."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import lru_cache
from importlib.resources import files
from threading import RLock
from typing import Any, Callable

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

_PACKAGED_CYCLE_FILES = (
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
    _month_mask: int = field(init=False, repr=False, compare=False, hash=False)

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

        # Avoid copying if eligible_months / rules are already the target immutable types.
        months = (
            self.eligible_months
            if type(self.eligible_months) is frozenset
            else frozenset(self.eligible_months)
        )
        if any(type(m) is not int or not 1 <= m <= 12 for m in months):
            raise InvalidCycleError(
                "eligible_months must only contain integers in 1..12."
            )
        object.__setattr__(self, "eligible_months", months)

        rules = (
            self.listing_rules
            if type(self.listing_rules) is tuple
            else tuple(self.listing_rules)
        )
        if any(not isinstance(r, ListingRule) for r in rules):
            raise InvalidCycleError("listing_rules must contain ListingRule instances.")
        object.__setattr__(self, "listing_rules", rules)

        excl = (
            self.exclusion_rules
            if type(self.exclusion_rules) is tuple
            else tuple(self.exclusion_rules)
        )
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

        # Validate absence of conflicting explicit exclusion on explicitly required months.
        excluded_all_months: set[int] = set()
        for ex in excl:
            if (
                isinstance(ex, ExclusionRule)
                and ex.effective_from is None
                and ex.effective_to is None
            ):
                excluded_all_months.update(ex.excluded_months)
        effective_mask_months = months - excluded_all_months
        if months:
            for lr in rules:
                if (
                    isinstance(lr, EligibleMonthRule)
                    and lr.months
                    and not (lr.months & effective_mask_months)
                ):
                    raise ConflictingListingRuleError(
                        "ExclusionRule eliminates all months required by EligibleMonthRule."
                    )

        # Pack eligible months into a 12-bit integer mask for O(1) bit-test lookups.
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

        # Direct attribute coercion avoids dynamic getattr() loop overhead.
        if self.first_listing_at is not None and not isinstance(
            self.first_listing_at, UTCTimestamp
        ):
            object.__setattr__(
                self, "first_listing_at", UTCTimestamp(self.first_listing_at)
            )
        if self.first_trade_at is not None and not isinstance(
            self.first_trade_at, UTCTimestamp
        ):
            object.__setattr__(
                self, "first_trade_at", UTCTimestamp(self.first_trade_at)
            )
        if self.last_trade_at is not None and not isinstance(
            self.last_trade_at, UTCTimestamp
        ):
            object.__setattr__(self, "last_trade_at", UTCTimestamp(self.last_trade_at))
        if self.as_of is not None and not isinstance(self.as_of, UTCTimestamp):
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of))

        provs = (
            self.provenance
            if type(self.provenance) is tuple
            else tuple(self.provenance)
        )
        if any(not isinstance(p, CalendarProvenance) for p in provs):
            raise InvalidCycleError(
                "ContractListing.provenance must contain CalendarProvenance items."
            )
        object.__setattr__(self, "provenance", provs)


# O(1) dispatch builders for deserialising reference-data listing rules.
def _build_rolling(p: dict[str, Any], rid: Any) -> ListingRule:
    return RollingHorizonRule(
        horizon_type=ListingHorizonType.from_wire(
            p.get("horizon_type", "eligible_contracts")
        ),
        count=p.get("count"),
        years=p.get("years"),
        months=p.get("months"),
        days=p.get("days"),
        rule_id=rid,
    )


def _build_consecutive_month(p: dict[str, Any], rid: Any) -> ListingRule:
    return ConsecutiveMonthRule(
        count=int(p["count"]),
        include_current=bool(p.get("include_current", True)),
        rule_id=rid,
    )


def _build_consecutive_day(p: dict[str, Any], rid: Any) -> ListingRule:
    return ConsecutiveDayRule(
        count=int(p["count"]),
        business_days_only=bool(p.get("business_days_only", True)),
        rule_id=rid,
    )


def _build_consecutive_week(p: dict[str, Any], rid: Any) -> ListingRule:
    return ConsecutiveWeekRule(count=int(p["count"]), rule_id=rid)


def _build_serial(p: dict[str, Any], rid: Any) -> ListingRule:
    return SerialListingRule(
        count=int(p["count"]),
        include_current=bool(p.get("include_current", True)),
        rule_id=rid,
    )


def _build_deferred(p: dict[str, Any], rid: Any) -> ListingRule:
    return DeferredListingRule(
        months=frozenset(p["months"]),
        horizon_years=p.get("horizon_years"),
        count=p.get("count"),
        after_month_offset=int(p.get("after_month_offset", 0)),
        rule_id=rid,
    )


def _build_quarterly(p: dict[str, Any], rid: Any) -> ListingRule:
    return QuarterlyCycleRule(
        months=frozenset(p.get("months", (3, 6, 9, 12))),
        years=p.get("years"),
        count=p.get("count"),
        rule_id=rid,
    )


def _build_annual(p: dict[str, Any], rid: Any) -> ListingRule:
    return AnnualCycleRule(
        months=frozenset(p.get("months", (12,))),
        years=p.get("years"),
        count=p.get("count"),
        rule_id=rid,
    )


def _build_seasonal(p: dict[str, Any], rid: Any) -> ListingRule:
    return SeasonalCycleRule(
        seasons=tuple(p.get("seasons", ("SUMMER", "WINTER"))),
        count=p.get("count"),
        years=p.get("years"),
        rule_id=rid,
    )


def _build_hybrid(p: dict[str, Any], rid: Any) -> ListingRule:
    return HybridListingRule(
        rules=tuple(_rule_from_dict(r) for r in p["rules"]), rule_id=rid
    )


def _build_eligible_months(p: dict[str, Any], rid: Any) -> ListingRule:
    return EligibleMonthRule(
        months=frozenset(p["months"]), count=p.get("count"), rule_id=rid
    )


def _build_maximum_maturity(p: dict[str, Any], rid: Any) -> ListingRule:
    return MaximumMaturityRule(
        max_months=p.get("max_months"),
        max_days=p.get("max_days"),
        terminal_date=date.fromisoformat(p["terminal_date"])
        if p.get("terminal_date")
        else None,
        rule_id=rid,
    )


_RULE_BUILDERS: dict[str, Callable[[dict[str, Any], Any], ListingRule]] = {
    "rolling_eligible_contracts": _build_rolling,
    "rolling_horizon": _build_rolling,
    "consecutive_month": _build_consecutive_month,
    "consecutive_day": _build_consecutive_day,
    "consecutive_week": _build_consecutive_week,
    "serial": _build_serial,
    "deferred": _build_deferred,
    "quarterly": _build_quarterly,
    "annual": _build_annual,
    "seasonal": _build_seasonal,
    "hybrid": _build_hybrid,
    "eligible_months": _build_eligible_months,
    "maximum_maturity": _build_maximum_maturity,
}


def _rule_from_dict(payload: dict[str, Any]) -> ListingRule:
    rtype = str(payload.get("type", "")).strip().lower()
    builder = _RULE_BUILDERS.get(rtype)
    if builder is None:
        raise InvalidCycleError(
            f"Unsupported reference-data listing rule type {rtype!r}."
        )
    return builder(payload, payload.get("rule_id"))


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


@lru_cache(maxsize=1)
def _load_packaged_cycles() -> tuple[tuple[ContractCycle, tuple[str, ...]], ...]:
    """Parse packaged JSON cycle files once per process and cache immutable specs."""
    base = files("commodex.core.calendar").joinpath(
        "reference_data", "contract_cycles"
    )
    loaded: list[tuple[ContractCycle, tuple[str, ...]]] = []
    for rel in _PACKAGED_CYCLE_FILES:
        node = base.joinpath(*rel.split("/"))
        try:
            raw = node.read_text(encoding="utf-8")
        except (FileNotFoundError, OSError):
            continue
        data = json.loads(raw)
        for item in data.get("cycles", ()):
            c = cycle_from_dict(item)
            codes = tuple(str(code).upper() for code in item.get("product_codes", ()))
            loaded.append((c, codes))
    return tuple(loaded)


class ContractCycleRegistry:
    """Thread-safe explicit registry storing versioned commodity ContractCycle specs."""

    def __init__(self, *, load_defaults: bool = False) -> None:
        self._lock = RLock()
        # Primary O(1) store preserving insertion order by (cycle_id, version).
        self._by_key: dict[tuple[str, str], ContractCycle] = {}
        # Secondary indices for O(1) candidate lookup by upper-cased cycle_id or product_id.
        self._by_cycle_id: dict[str, dict[str, ContractCycle]] = {}
        self._by_product: dict[str, dict[tuple[str, str], ContractCycle]] = {}
        self._aliases: dict[tuple[str, str], str] = {}
        # Lazily populated tuple cache for list_cycles().
        self._cycles_tuple_cache: tuple[ContractCycle, ...] | None = None

        if load_defaults:
            self._load_packaged_reference_data()

    def _load_packaged_reference_data(self) -> None:
        for c, codes in _load_packaged_cycles():
            self.register_contract_cycle(c, overwrite=True)
            ex_u = c.exchange_id.upper()
            ex_short = ex_u.rsplit(".", 1)[-1] if "." in ex_u else None
            for code_u in codes:
                self._aliases[(ex_u, code_u)] = c.cycle_id
                if ex_short is not None:
                    self._aliases[(ex_short, code_u)] = c.cycle_id

    def register_contract_cycle(
        self, cycle: ContractCycle, *, overwrite: bool = False
    ) -> ContractCycle:
        if not isinstance(cycle, ContractCycle):
            raise InvalidCycleError("Expected a ContractCycle instance.")
        key = (cycle.cycle_id, cycle.version)
        cid_u = cycle.cycle_id.upper()
        prod_u = cycle.product_id.upper()
        ex_u = cycle.exchange_id.upper()
        ex_short = ex_u.rsplit(".", 1)[-1] if "." in ex_u else None

        with self._lock:
            existing = self._by_key.get(key)
            if existing is not None:
                if not overwrite:
                    raise InvalidCycleError(f"Duplicate cycle registration {key}.")
                # Clean up stale product index entry if product_id changed on overwrite.
                old_prod_u = existing.product_id.upper()
                if old_prod_u != prod_u:
                    old_bucket = self._by_product.get(old_prod_u)
                    if old_bucket is not None:
                        old_bucket.pop(key, None)
                # Re-insert to preserve original "remove then append" ordering semantics.
                del self._by_key[key]

            self._by_key[key] = cycle
            self._cycles_tuple_cache = None

            cid_bucket = self._by_cycle_id.get(cid_u)
            if cid_bucket is None:
                self._by_cycle_id[cid_u] = {cycle.version: cycle}
            else:
                cid_bucket[cycle.version] = cycle

            prod_bucket = self._by_product.get(prod_u)
            if prod_bucket is None:
                self._by_product[prod_u] = {key: cycle}
            else:
                prod_bucket[key] = cycle

            self._aliases[(ex_u, prod_u)] = cycle.cycle_id
            if ex_short is not None:
                self._aliases[(ex_short, prod_u)] = cycle.cycle_id
            return cycle

    def list_cycles(self) -> tuple[ContractCycle, ...]:
        with self._lock:
            if self._cycles_tuple_cache is None:
                self._cycles_tuple_cache = tuple(self._by_key.values())
            return self._cycles_tuple_cache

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
            candidates: list[ContractCycle]
            if cycle_id is None and product is not None:
                prod_u = product.strip().upper()
                ex_u = exchange.strip().upper() if exchange is not None else None
                ex_prefixed = f"EXCHANGE.{ex_u}" if ex_u is not None else None

                target_id: str | None = None
                if ex_u is not None:
                    target_id = (
                        self._aliases.get((ex_u, prod_u))
                        or self._aliases.get((ex_prefixed, prod_u))  # type: ignore[arg-type]
                        or self._aliases.get((ex_u, f"{ex_u}.{prod_u}"))
                    )

                # Gather candidates from indexed buckets instead of scanning all cycles.
                seen: dict[tuple[str, str], ContractCycle] = {}
                if target_id is not None:
                    for c in self._by_cycle_id.get(target_id.upper(), {}).values():
                        seen[(c.cycle_id, c.version)] = c
                for c in self._by_product.get(prod_u, {}).values():
                    seen[(c.cycle_id, c.version)] = c
                if ex_u is not None:
                    for c in self._by_product.get(f"{ex_u}.{prod_u}", {}).values():
                        seen[(c.cycle_id, c.version)] = c

                if ex_u is not None:
                    candidates = [
                        c
                        for c in seen.values()
                        if (
                            (ce := c.exchange_id.upper()) == ex_u
                            or ce == ex_prefixed
                            or ce.rsplit(".", 1)[-1] == ex_u
                        )
                    ]
                else:
                    candidates = list(seen.values())
            elif cycle_id is not None:
                candidates = list(
                    self._by_cycle_id.get(cycle_id.strip().upper(), {}).values()
                )
            else:
                raise UnknownCycleError(
                    "Supply cycle_id or (exchange, product) selector."
                )

        # Single-pass filtering outside the lock (ContractCycle instances are immutable).
        matches: list[ContractCycle] = []
        for c in candidates:
            if c.status == CalendarStatus.WITHDRAWN:
                continue
            if version is not None and c.version != version:
                continue
            if effective_date is not None and not (
                c.effective_from <= effective_date
                and (c.effective_to is None or effective_date < c.effective_to)
            ):
                continue
            if (
                cutoff is not None
                and c.provenance.published_at is not None
                and c.provenance.published_at > cutoff
            ):
                continue
            matches.append(c)

        if not matches:
            raise UnknownCycleError(
                f"No ContractCycle found for cycle_id={cycle_id!r}, exchange={exchange!r}, product={product!r}, as_of={as_of!r}."
            )
        # Fast path: skip sort-key allocation when only one version matches.
        if len(matches) == 1:
            return matches[0]

        min_dt = datetime.min.replace(tzinfo=cutoff.value.tzinfo if cutoff else None)
        return max(
            matches,
            key=lambda c: (
                c.effective_from,
                c.provenance.published_at.value
                if c.provenance.published_at
                else min_dt,
                c.version,
            ),
        )


_DEFAULT_REGISTRY: ContractCycleRegistry | None = None
_DEFAULT_REGISTRY_LOCK = RLock()


def default_cycle_registry() -> ContractCycleRegistry:
    """Return the process-wide default registry using double-checked locking."""
    global _DEFAULT_REGISTRY
    reg = _DEFAULT_REGISTRY
    if reg is not None:
        return reg
    with _DEFAULT_REGISTRY_LOCK:
        if _DEFAULT_REGISTRY is None:
            _DEFAULT_REGISTRY = ContractCycleRegistry(load_defaults=True)
        return _DEFAULT_REGISTRY


def register_contract_cycle(cycle: ContractCycle, *, registry: ContractCycleRegistry | None = None, overwrite: bool = False,) -> ContractCycle:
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