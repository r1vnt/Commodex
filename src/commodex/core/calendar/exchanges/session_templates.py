"""Resolve the effective published template; never infer a generic venue schedule."""

from dataclasses import dataclass, replace

from .. import sessions
from .base import resolve_product_calendar
from .registry import require_reference, snapshot
from .types import ReferenceMetadata, stamp


@dataclass(frozen=True, slots=True)
class RelativeSessionTemplate:
    template_id: str
    template: object
    metadata: ReferenceMetadata
    open_anchor: str = "trade_date"
    close_anchor: str = "trade_date"
    open_lag: int = 0
    close_lag: int = 0
    anchor_calendar_id: str | None = None
    anchor_calendar_version: str | None = None
    zero_policy: str = "raise"

    def __post_init__(self):
        from ..types import SessionTemplate
        from .identifiers import validate_identifier

        validate_identifier(self.template_id)
        if not isinstance(self.template, SessionTemplate) or not isinstance(
            self.metadata, ReferenceMetadata
        ):
            raise TypeError(
                "Relative templates require a scalar template and reference metadata."
            )
        for anchor in (self.open_anchor, self.close_anchor):
            if anchor not in {"trade_date", "business_day", "trading_day"}:
                raise ValueError("Unknown relative session date anchor.")
        if any(
            type(value) is not int or abs(value) > 366
            for value in (self.open_lag, self.close_lag)
        ):
            raise ValueError("Relative template lags require bounded integer offsets.")
        if self.zero_policy not in {"raise", "following", "preceding", "unadjusted"}:
            raise ValueError("Unknown zero-lag anchor policy.")
        if (
            any(
                anchor != "trade_date"
                for anchor in (self.open_anchor, self.close_anchor)
            )
            and self.anchor_calendar_id is None
        ):
            raise ValueError(
                "Business/trading-relative openings require an explicit anchor calendar."
            )
        if self.anchor_calendar_id is not None:
            validate_identifier(self.anchor_calendar_id)


@dataclass(frozen=True, slots=True)
class MaterialisedSessionTemplate:
    template: object
    as_of: object
    calendar_versions: tuple
    is_projected: bool
    warnings: tuple[str, ...]


def materialise_session_template(
    record, trade_date, *, registry, as_of=None, strict=True, current_calendar_id=None
):
    """Resolve previous business/trading dates before local clock localisation.

    Trading anchors must be an independently published calendar, rather than a
    recursive reference to the same template being constructed.
    Business/trading anchors replace the corresponding calendar-day offset;
    trade_date anchors retain the scalar template offset plus the explicit lag.
    """
    if not isinstance(record, RelativeSessionTemplate):
        raise TypeError("Expected RelativeSessionTemplate.")
    state, cutoff = snapshot(registry), stamp(as_of)
    require_reference(record.metadata, trade_date, cutoff, strict)
    from .. import business_days as bd
    from .. import trading_days as td
    from ..historical import bind_calendar

    resolver = None
    if record.anchor_calendar_id is not None:
        if (
            "trading_day" in (record.open_anchor, record.close_anchor)
            and record.anchor_calendar_id == current_calendar_id
        ):
            raise ValueError(
                "Recursive trading-date template anchor requires an independent calendar source."
            )
        resolver = bind_calendar(
            record.anchor_calendar_id,
            registry=state.calendars,
            version=record.anchor_calendar_version,
            as_of=cutoff,
            unknown_publication="raise" if strict else "include_unpublished",
            allow_projected=not strict,
        )

    def anchor(kind, lag):
        if kind == "trade_date":
            from ..calendar_days import add_days

            return add_days(trade_date, lag)
        if kind == "business_day":
            return bd.add_business_days(
                trade_date, lag, resolver, zero_policy=record.zero_policy
            )
        result = td.add_trading_days(
            trade_date,
            lag,
            resolver,
            zero_policy=record.zero_policy,
            policy=td.TradingDayPolicy(allow_projected=not strict),
            as_of=cutoff,
            return_result=True,
        )
        return result.value

    opening, closing = (
        anchor(record.open_anchor, record.open_lag),
        anchor(record.close_anchor, record.close_lag),
    )
    opening_offset = (opening - trade_date).days + (
        record.template.open_day_offset if record.open_anchor == "trade_date" else 0
    )
    closing_offset = (closing - trade_date).days + (
        record.template.close_day_offset if record.close_anchor == "trade_date" else 0
    )
    if not -366 <= opening_offset <= closing_offset <= 366:
        raise ValueError(
            "Resolved relative session exceeds supported day-offset bounds."
        )
    template = replace(
        record.template, open_day_offset=opening_offset, close_day_offset=closing_offset
    )
    # The scalar session engine applies its existing DST ambiguity and
    # nonexistent-time policies when the resolved local clocks are instantiated.
    report = None if resolver is None else resolver.report(None)
    return MaterialisedSessionTemplate(
        template,
        cutoff,
        () if report is None else report.calendar_versions,
        record.metadata.projection_status.value in {"projected", "provisional"}
        or report is not None
        and report.is_projected,
        () if report is None else report.warnings,
    )


def resolve_session_template(product, day, **options):
    resolved = resolve_product_calendar(product, day, **options)
    notices = [
        item
        for item in resolved.calendar.overrides
        if item.trade_date == day and sessions._visible(item.provenance, resolved.as_of)
    ]
    notice = sessions._select(
        notices, lambda item: sessions._publication(item.provenance)
    )
    if notice is not None and notice.closed:
        return ()
    if notice is not None and notice.templates is not None:
        return notice.templates
    candidates = [
        item
        for item in resolved.calendar.schedules
        if item.effective_from <= day
        and (item.effective_to is None or day < item.effective_to)
        and sessions._visible(item.provenance, resolved.as_of)
    ]
    selected = sessions._select(
        candidates,
        lambda item: (sessions._publication(item.provenance), item.effective_from),
    )
    if selected is None:
        raise ValueError("Published session template is unavailable.")
    return selected.templates


__all__ = (
    "MaterialisedSessionTemplate",
    "RelativeSessionTemplate",
    "materialise_session_template",
    "resolve_session_template",
)
