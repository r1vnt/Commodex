"""Product-specific calendar resolution; generic exchange fallback is forbidden."""

from dataclasses import dataclass, field, replace
from types import MappingProxyType

from .. import sessions as engine
from ..enums import CalendarStatus
from .registry import (
    MarketCalendarError,
    MissingMarketCalendarError,
    require_reference,
    select_record,
    snapshot,
)
from .types import civil, stamp


def resolve_identity(state, value, field):
    if value is None:
        return None
    matches = {
        getattr(item, field)
        for item in state.markets
        if getattr(item, field) is not None
        and (
            value == getattr(item, field)
            or value == item.name
            or value in item.aliases
            or value == getattr(item, field).split(".")[-1]
        )
    }
    if len(matches) > 1:
        raise MarketCalendarError("Ambiguous market/venue identity.")
    return next(iter(matches)) if matches else value


@dataclass(frozen=True, slots=True)
class ResolvedProductCalendar:
    product: object
    assignment: object
    calendar: object
    calendar_version: str
    as_of: object
    trace: tuple
    applied_overrides: tuple[str, ...]
    permission_overrides: object = field(default_factory=lambda: MappingProxyType({}))


def _visible_notice(item, cutoff, strict):
    publication = item.provenance.published_at
    if cutoff is not None and publication is not None and publication > cutoff:
        return False
    if strict and publication is None:
        raise MissingMarketCalendarError("Override publication timestamp is unknown.")
    return True


def resolve_product_calendar(
    product,
    day,
    *,
    registry,
    exchange=None,
    venue=None,
    as_of=None,
    strict=True,
    contract_id=None,
    allowed_market_ids=(),
):
    state, cutoff = snapshot(registry), stamp(as_of)
    civil(day)
    if type(strict) is not bool:
        raise TypeError("strict must be a bool.")
    exchange, venue = (
        resolve_identity(state, exchange, "exchange_id"),
        resolve_identity(state, venue, "venue_id"),
    )
    rows = tuple(
        item
        for item in state.products
        if item.product_id == product or item.native_code == product
    )
    identifiers = {item.product_id for item in rows}
    selected = []
    for identifier in identifiers:
        try:
            candidate = select_record(
                tuple(item for item in state.products if item.product_id == identifier),
                day,
                cutoff,
                strict=strict,
            )
        except MissingMarketCalendarError:
            continue
        if product not in (candidate.product_id, candidate.native_code):
            continue
        if allowed_market_ids and candidate.market_id not in allowed_market_ids:
            continue
        if (
            exchange is None
            or candidate.exchange_id == exchange
            or candidate.exchange_id.split(".")[-1] == exchange
        ) and (
            venue is None
            or candidate.venue_id == venue
            or candidate.venue_id.split(".")[-1] == venue
        ):
            selected.append(candidate)
    if len(selected) != 1:
        raise MissingMarketCalendarError(
            "A unique effective product/venue mapping is required; no exchange-wide fallback is permitted."
        )
    product = selected[0]
    require_reference(product.metadata, day, cutoff, strict)
    targets = []
    if product.exchange_group_id is not None:
        targets.append(("exchange_group", product.exchange_group_id))
    targets.extend((("exchange", product.exchange_id), ("venue", product.venue_id)))
    if product.market_segment_id is not None:
        targets.append(("market_segment", product.market_segment_id))
    if product.product_group_id is not None:
        targets.append(("product_group", product.product_group_id))
    targets.append(("product", product.product_id))
    if contract_id is not None:
        targets.append(("contract", contract_id))
    trace = [
        {
            "stage": "product_identity",
            "product_id": product.product_id,
            "venue_id": product.venue_id,
            "version": product.metadata.calendar_version,
            "published_at": product.metadata.published_at,
            "recorded_at": product.metadata.recorded_at,
        }
    ]
    active = []
    for scope, identifier in targets:
        rows = tuple(
            item
            for item in state.assignments
            if item.target_type == scope
            and item.target_id == identifier
            and item.activity == "trading"
        )
        for assignment_id in sorted({item.assignment_id for item in rows}):
            try:
                assignment = select_record(
                    tuple(item for item in rows if item.assignment_id == assignment_id),
                    day,
                    cutoff,
                    strict=strict,
                )
            except MissingMarketCalendarError:
                continue
            require_reference(assignment.metadata, day, cutoff, strict)
            active.append(assignment)
    bases = [
        item
        for item in active
        if item.target_type == "product" and item.calendar_id is not None
    ]
    if not bases and product.inherit_calendar_from is not None:
        scope, identifier = product.inherit_calendar_from
        bases = [
            item
            for item in active
            if (item.target_type, item.target_id) == (scope, identifier)
            and item.calendar_id is not None
        ]
        trace.append(
            {"stage": "explicit_inheritance", "scope": scope, "target_id": identifier}
        )
    if len(bases) != 1:
        raise MissingMarketCalendarError(
            "Product requires one dedicated assignment or an explicit, unique inheritance mapping."
        )
    base = bases[0]
    view = state.calendars.get_calendar(
        base.calendar_id,
        version=base.metadata.calendar_version,
        on_date=day,
        as_of=cutoff,
        include_unpublished=not strict,
    )
    calendar = getattr(view, "definition", view)
    if not isinstance(calendar, engine.SessionCalendar):
        raise MissingMarketCalendarError(
            "A trading product must resolve to a session calendar."
        )
    trace.append(
        {
            "stage": "calendar",
            "calendar_id": view.calendar_id,
            "calendar_version": view.version,
            "assignment_id": base.assignment_id,
            "source_hash": base.metadata.source_content_hash,
        }
    )
    available = [
        item
        for item in calendar.overrides
        if item.trade_date == day and _visible_notice(item, cutoff, strict)
    ]
    current = engine._select(
        available, lambda item: engine._publication(item.provenance)
    )
    scope_rank = {scope: position for position, (scope, _) in enumerate(targets)}
    applied, seen, permissions, permission_pins = [], {}, {}, {}
    relative_ids = ()
    if current is not None:
        if current.provenance.status == CalendarStatus.WITHDRAWN:
            current = None
        else:
            from hashlib import sha256

            from ..serialisation import dumps

            identifier = (
                "derived-native-override:" + sha256(dumps(current).encode()).hexdigest()
            )
            applied.append(identifier)
            trace.append(
                {
                    "stage": "native_override",
                    "derived_id": identifier,
                    "published_at": current.provenance.published_at,
                    "document_title": current.provenance.document_title,
                }
            )
    for assignment in sorted(
        active,
        key=lambda item: (
            scope_rank[item.target_type],
            item.priority,
            ""
            if item.metadata.published_at is None
            else item.metadata.published_at.isoformat(),
            item.assignment_id,
        ),
    ):
        if assignment.relative_template_ids:
            relative_ids = assignment.relative_template_ids
            applied.append(assignment.assignment_id)
        for segment, value in assignment.permission_overrides.items():
            key = (
                assignment.target_type,
                assignment.priority,
                assignment.metadata.published_at,
                segment,
            )
            if key in permission_pins and permission_pins[key] != value:
                raise MarketCalendarError("Equally ranked permission notices conflict.")
            permission_pins[key] = value
            permissions[segment] = value
            applied.append(assignment.assignment_id)
            trace.append(
                {
                    "stage": "permissions",
                    "assignment_id": assignment.assignment_id,
                    "segment": segment,
                    "version": assignment.metadata.calendar_version,
                    "published_at": assignment.metadata.published_at,
                }
            )
        for override in assignment.overrides:
            if override.trade_date != day or not _visible_notice(
                override, cutoff, strict
            ):
                continue
            if override.calendar_id != calendar.calendar_id:
                raise MarketCalendarError(
                    "Product override references a different calendar."
                )
            key = (
                assignment.target_type,
                assignment.priority,
                override.provenance.published_at,
            )
            if key in seen and seen[key] != override:
                raise MarketCalendarError(
                    "Conflicting official notices have equal scope, priority and publication time."
                )
            seen[key] = override
            if override.reopen and not assignment.authorize_reopening:
                raise MarketCalendarError(
                    "Product reopening requires explicit authorisation."
                )
            if override.closed or current is None or override.reopen:
                current = override
            elif current.closed:
                trace.append(
                    {
                        "stage": "override",
                        "assignment_id": assignment.assignment_id,
                        "decision": "closure_preserved",
                    }
                )
                continue
            else:
                current = replace(
                    current,
                    templates=current.templates
                    if override.templates is None
                    else override.templates,
                    open_at=current.open_at
                    if override.open_at is None
                    else override.open_at,
                    close_at=current.close_at
                    if override.close_at is None
                    else override.close_at,
                    interruptions=tuple(
                        dict.fromkeys((*current.interruptions, *override.interruptions))
                    ),
                    provenance=override.provenance,
                )
            applied.append(assignment.assignment_id)
            trace.append(
                {
                    "stage": "override",
                    "assignment_id": assignment.assignment_id,
                    "scope": assignment.target_type,
                    "version": assignment.metadata.calendar_version,
                    "published_at": assignment.metadata.published_at,
                    "decision": "applied",
                }
            )
    if relative_ids and not (current is not None and current.closed):
        from ..enums import VerificationStatus
        from ..types import CalendarProvenance
        from .session_templates import materialise_session_template

        records = [
            select_record(
                tuple(
                    item
                    for item in state.relative_templates
                    if item.template_id == identifier
                ),
                day,
                cutoff,
                strict=strict,
            )
            for identifier in relative_ids
        ]
        if cutoff is not None and any(
            item.metadata.published_at is None for item in records
        ):
            raise MissingMarketCalendarError(
                "Relative template publication time is unknown at the requested cutoff."
            )
        results = [
            materialise_session_template(
                item,
                day,
                registry=state,
                as_of=cutoff,
                strict=strict,
                current_calendar_id=calendar.calendar_id,
            )
            for item in records
        ]
        original = current.provenance if current is not None else None
        if original is None:
            schedule = engine._select(
                [
                    item
                    for item in calendar.schedules
                    if item.effective_from <= day
                    and (item.effective_to is None or day < item.effective_to)
                    and engine._visible(item.provenance, cutoff)
                ],
                lambda item: (
                    engine._publication(item.provenance),
                    item.effective_from,
                ),
            )
            original = None if schedule is None else schedule.provenance
        tiers = [item.metadata.verification_status for item in records] + (
            [] if original is None else [original.verification_status]
        )
        ranking = {
            VerificationStatus.UNVERIFIED: 0,
            VerificationStatus.SYNTHETIC: 0,
            VerificationStatus.INDEPENDENTLY_VERIFIED: 1,
            VerificationStatus.OFFICIAL_REFERENCE_VERIFIED: 2,
        }
        publications = [
            item.metadata.published_at
            for item in records
            if item.metadata.published_at is not None
        ]
        if original is not None and original.published_at is not None:
            publications.append(original.published_at)
        projected = (
            any(item.is_projected for item in results)
            or original is not None
            and original.status
            in {CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL}
        )
        provenance = CalendarProvenance(
            "Derived relative session templates",
            source_id="COMMODEX.RELATIVE_SESSION_TEMPLATES",
            published_at=max(publications) if publications else None,
            status=CalendarStatus.PROJECTED if projected else CalendarStatus.CONFIRMED,
            verification_status=min(tiers, key=ranking.get),
            notes=(
                "Verification tier describes input references, not independent certification of this calculation.",
            ),
        )
        templates = tuple(item.template for item in results)
        current = (
            engine.SessionOverride(
                calendar.calendar_id, day, templates=templates, provenance=provenance
            )
            if current is None
            else replace(current, templates=templates, provenance=provenance)
        )
        for record, result in zip(records, results):
            trace.append(
                {
                    "stage": "relative_template",
                    "template_id": record.template_id,
                    "version": record.metadata.calendar_version,
                    "published_at": record.metadata.published_at,
                    "anchor_calendar_versions": result.calendar_versions,
                    "is_projected": result.is_projected,
                    "warnings": result.warnings,
                }
            )
    if current is not None:
        calendar = replace(
            calendar,
            overrides=tuple(
                item for item in calendar.overrides if item.trade_date != day
            )
            + (current,),
        )
    return ResolvedProductCalendar(
        product,
        base,
        calendar,
        view.version,
        cutoff,
        tuple(MappingProxyType(item) for item in trace),
        tuple(dict.fromkeys(applied)),
        MappingProxyType(permissions),
    )


@dataclass(frozen=True, slots=True)
class ProductCalendarHandle:
    registry: object
    product: str
    exchange: str | None = None
    venue: str | None = None
    as_of: object = None
    strict: bool = True
    contract_id: str | None = None
    allowed_market_ids: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "registry", snapshot(self.registry))
        object.__setattr__(self, "as_of", stamp(self.as_of))
        object.__setattr__(self, "allowed_market_ids", tuple(self.allowed_market_ids))
        if any(
            type(value) is not str or not value for value in self.allowed_market_ids
        ):
            raise ValueError("Market scope requires explicit identifiers.")
        if type(self.strict) is not bool:
            raise TypeError("strict must be a bool.")
        if not any(
            item.product_id == self.product or item.native_code == self.product
            for item in self.registry.products
        ):
            raise MissingMarketCalendarError(
                "Product is not registered; a discovery identity does not establish a listed schedule."
            )

    def _at(self, as_of):
        cutoff = stamp(as_of)
        if self.as_of is not None and cutoff is not None and self.as_of != cutoff:
            raise MarketCalendarError(
                "Product-calendar cutoff conflicts with its snapshot."
            )
        return replace(self, as_of=self.as_of if cutoff is None else cutoff)

    def resolve(self, day, *, as_of=None):
        handle = self._at(as_of)
        return resolve_product_calendar(
            handle.product,
            day,
            registry=handle.registry,
            exchange=handle.exchange,
            venue=handle.venue,
            as_of=handle.as_of,
            strict=handle.strict,
            contract_id=handle.contract_id,
            allowed_market_ids=handle.allowed_market_ids,
        )

    def session_for_date(self, day, *, as_of=None):
        resolved = self.resolve(day, as_of=as_of)
        if self.strict:
            from ..enums import VerificationStatus
            from ..exchange_calendars import _source_provenance

            source = _source_provenance(resolved, day)
            if source.status not in {
                CalendarStatus.CONFIRMED,
                CalendarStatus.REVISED,
            } or source.verification_status not in {
                VerificationStatus.INDEPENDENTLY_VERIFIED,
                VerificationStatus.OFFICIAL_REFERENCE_VERIFIED,
            }:
                raise MissingMarketCalendarError(
                    "Underlying product session source is unconfirmed or unverified."
                )
        session = engine.get_session(resolved.calendar, day, as_of=resolved.as_of)
        if session is not None and resolved.permission_overrides:
            from .registry import UnknownTradingPermissionError

            intervals = []
            for item in session.intervals:
                permissions = resolved.permission_overrides.get(item.segment)
                if permissions is None:
                    intervals.append(item)
                    continue
                if any(
                    value is None
                    for value in (
                        permissions.trade_execution,
                        permissions.order_entry,
                        permissions.order_cancellation,
                    )
                ):
                    raise UnknownTradingPermissionError(
                        "The scalar session protocol cannot collapse unknown permissions; query the exchange facade for the tri-state record."
                    )
                intervals.append(
                    replace(
                        item,
                        execution_allowed=permissions.trade_execution,
                        order_entry_allowed=permissions.order_entry,
                        order_cancel_allowed=permissions.order_cancellation,
                    )
                )
            session = replace(session, intervals=tuple(intervals))
        return session

    def is_trading_day(self, day, *, as_of=None):
        session = self.session_for_date(day, as_of=as_of)
        return session is not None and bool(
            engine.get_session_intervals(session, permission="execution")
        )

    def session_for_timestamp(self, timestamp, *, as_of=None):
        from ..exchange_calendars import get_trade_date

        day = get_trade_date(self, timestamp, as_of=as_of)
        return None if day is None else self.session_for_date(day, as_of=as_of)


def explain_calendar_resolution(*args, **options):
    return resolve_product_calendar(*args, **options)


def trace_calendar_resolution(*args, **options):
    return resolve_product_calendar(*args, **options).trace


def resolve_exchange_calendar(exchange, **options):
    from ..exchange_calendars import _assigned_calendar

    return _assigned_calendar("exchange", exchange, **options)


def resolve_venue_calendar(venue, **options):
    from ..exchange_calendars import _assigned_calendar

    return _assigned_calendar("venue", venue, **options)


def resolve_product_group_calendar(product_group, **options):
    from ..exchange_calendars import _assigned_calendar

    return _assigned_calendar("product_group", product_group, **options)


__all__ = (
    "ProductCalendarHandle",
    "ResolvedProductCalendar",
    "explain_calendar_resolution",
    "resolve_exchange_calendar",
    "resolve_product_calendar",
    "resolve_product_group_calendar",
    "resolve_venue_calendar",
    "trace_calendar_resolution",
)
