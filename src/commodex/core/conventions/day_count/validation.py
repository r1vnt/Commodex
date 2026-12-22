"""Technical checks for day-count inputs, definitions and registries.

Input checks (periods, options, contexts) raise :class:`DayCountValidationError`
before a calculation starts. That error is a ``ValueError``, like the errors
the calculators raise themselves. Behavioural checks run a calculator over
sample periods and *return* issues rather than raising, so a catalogue can be
audited in one pass. Success makes no claim that a convention matches any
market's documentation.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, fields
from datetime import date, datetime
from decimal import Decimal
from inspect import Parameter, signature
from typing import Any, Final

from ..exceptions import InvalidDayCountError
from .registry import DEFAULT_REGISTRY, DayCountRegistry
from .types import DayCountContext, DayCountConvention

__all__ = [
    "DEFAULT_SAMPLE_PERIODS",
    "DayCountIssue",
    "DayCountValidationError",
    "check_calculator",
    "validate_context",
    "validate_definition",
    "validate_options",
    "validate_period",
    "validate_registry",
]

# Month ends, February in leap and common years, a 31st, and a multi-year span.
DEFAULT_SAMPLE_PERIODS: Final[tuple[tuple[date, date], ...]] = (
    (date(2024, 1, 15), date(2024, 7, 15)),
    (date(2024, 1, 31), date(2024, 2, 29)),
    (date(2023, 2, 28), date(2023, 3, 31)),
    (date(2024, 2, 29), date(2025, 2, 28)),
    (date(2023, 12, 31), date(2024, 3, 31)),
    (date(2020, 6, 30), date(2026, 6, 30)),
)

# DayCountContext fields that base.year_fraction never forwards as options.
_RUNTIME_FIELDS: Final[frozenset[str]] = frozenset({"calendar", "profile", "pricing_context"})


class DayCountValidationError(InvalidDayCountError):
    """Raised when a day-count input or definition fails a technical check."""

    default_code = "CONV_DC_VAL_001"


@dataclass(frozen=True, slots=True)
class DayCountIssue:
    """A behavioural check that failed for one sample period."""

    convention_id: str
    check: str
    start: date
    end: date
    message: str


def validate_period(start: object, end: object) -> None:
    """Require both civil dates or both timezone-aware datetimes.

    Reversed periods are allowed because day counts are signed.
    """
    kinds = {_kind(start, "start"), _kind(end, "end")}
    if len(kinds) != 1:
        raise DayCountValidationError("start and end must both be dates or both be datetimes")


def _kind(value: object, name: str) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise DayCountValidationError(f"{name} must be timezone-aware", field=name)
        return "datetime"
    if type(value) is date:
        return "date"
    raise DayCountValidationError(
        f"{name} must be a date or an aware datetime, got {type(value).__name__}", field=name
    )


def _accepted(function) -> tuple[frozenset[str], bool, frozenset[str]]:
    """Return (keyword names, accepts **kwargs, required keyword names)."""
    params = signature(function).parameters.values()
    named = [p for p in params if p.kind in (Parameter.POSITIONAL_OR_KEYWORD, Parameter.KEYWORD_ONLY)]
    var_kw = any(p.kind is Parameter.VAR_KEYWORD for p in params)
    # The first two parameters receive (start, end) positionally.
    positional = [p for p in params if p.kind in (Parameter.POSITIONAL_ONLY, Parameter.POSITIONAL_OR_KEYWORD)]
    taken = {p.name for p in positional[:2]}
    names = frozenset(p.name for p in named) - taken
    required = frozenset(
        p.name for p in named if p.default is Parameter.empty and p.name not in taken
    )
    return names, var_kw, required


def _definition(convention: DayCountConvention | str, registry: DayCountRegistry) -> DayCountConvention:
    if isinstance(convention, str):
        try:
            return registry.get(convention)
        except ValueError as exc:
            raise DayCountValidationError(str(exc), convention_id=convention) from exc
    if not isinstance(convention, DayCountConvention):
        raise TypeError("Expected a DayCountConvention or convention name")
    return convention


def validate_options(
    convention: DayCountConvention | str,
    options: Mapping[str, Any] | None = None,
    *,
    registry: DayCountRegistry = DEFAULT_REGISTRY,
    require_complete: bool = True,
) -> DayCountConvention:
    """Check option names against the convention's calculators before calculating.

    Unknown options are rejected. With ``require_complete``, required keyword
    inputs such as a BUS/252 ``calendar`` or an ACT/N ``denominator`` must be
    present. Returns the resolved definition.
    """
    definition = _definition(convention, registry)
    supplied = dict(options or {})
    fraction_names, fraction_var, required = _accepted(definition.year_fraction)
    count_names, count_var, _ = _accepted(definition.day_count)
    if not (fraction_var or count_var):
        if unknown := supplied.keys() - fraction_names - count_names:
            raise DayCountValidationError(
                f"Unexpected day-count options {sorted(unknown)} for {definition.convention_id}",
                convention_id=definition.convention_id,
                field=sorted(unknown)[0],
            )
    if require_complete and (missing := required - supplied.keys()):
        raise DayCountValidationError(
            f"{definition.convention_id} requires {sorted(missing)}",
            convention_id=definition.convention_id,
            field=sorted(missing)[0],
        )
    return definition


def validate_context(
    convention: DayCountConvention | str,
    context: DayCountContext,
    *,
    registry: DayCountRegistry = DEFAULT_REGISTRY,
    require_complete: bool = False,
) -> DayCountConvention:
    """Check that a reusable context only sets inputs the convention accepts.

    Calendar, profile and pricing-context fields are exposure inputs and are
    ignored here, matching :func:`~.base.year_fraction`.
    """
    if not isinstance(context, DayCountContext):
        raise TypeError("Expected DayCountContext")
    options = {
        f.name: getattr(context, f.name)
        for f in fields(DayCountContext)
        if f.name not in _RUNTIME_FIELDS and getattr(context, f.name) is not None
    }
    return validate_options(convention, options, registry=registry, require_complete=require_complete)


def validate_definition(convention: DayCountConvention) -> None:
    """Check identity and that both calculators accept ``(start, end)`` positionally."""
    if not isinstance(convention, DayCountConvention):
        raise TypeError("Expected DayCountConvention")
    for role in ("year_fraction", "day_count"):
        function = getattr(convention, role)
        try:
            params = list(signature(function).parameters.values())
        except (TypeError, ValueError) as exc:
            raise DayCountValidationError(
                f"{role} calculator has no inspectable signature",
                convention_id=convention.convention_id, field=role, cause=exc,
            ) from exc
        positional = [p for p in params if p.kind in (Parameter.POSITIONAL_ONLY, Parameter.POSITIONAL_OR_KEYWORD)]
        has_varargs = any(p.kind is Parameter.VAR_POSITIONAL for p in params)
        if len(positional) < 2 and not has_varargs:
            raise DayCountValidationError(
                f"{role} calculator must accept (start, end) positionally",
                convention_id=convention.convention_id, field=role,
            )
        # Options are always passed by keyword, so only positional-only extras are unreachable.
        extra = [
            p for p in positional[2:]
            if p.kind is Parameter.POSITIONAL_ONLY and p.default is Parameter.empty
        ]
        if extra:
            raise DayCountValidationError(
                f"{role} calculator has required positional-only parameters beyond (start, end): "
                f"{[p.name for p in extra]}; options are passed by keyword",
                convention_id=convention.convention_id, field=role,
            )


def check_calculator(
    convention: DayCountConvention | str,
    samples: Iterable[tuple[date, date]] = DEFAULT_SAMPLE_PERIODS,
    *,
    registry: DayCountRegistry = DEFAULT_REGISTRY,
    report_rejections: bool = True,
    **options: Any,
) -> tuple[DayCountIssue, ...]:
    """Run behavioural checks over sample periods and return any failures.

    Checks, for each ``(start, end)``:

    * ``zero``: a period from a date to itself counts zero.
    * ``antisymmetric``: reversing the dates negates both results.
    * ``sign``: the fraction has the numerator's sign.
    * ``rejected``: a calculator raised ``ValueError`` for the sample, e.g.
      30E/360 ISDA on a February month-end without maturity information.
      Omitted when ``report_rejections`` is False.
    * ``error``: a calculator raised any other exception.

    Pass required inputs (``calendar``, ``denominator``, ICMA reference
    periods) as keyword options. Use samples that suit the convention.
    """
    definition = validate_options(convention, options, registry=registry)
    cid = definition.convention_id
    count_names, count_var, _ = _accepted(definition.day_count)
    count_opts = options if count_var else {k: v for k, v in options.items() if k in count_names}
    issues: list[DayCountIssue] = []

    def note(check: str, start: date, end: date, message: str) -> None:
        issues.append(DayCountIssue(cid, check, start, end, message))

    for start, end in samples:
        validate_period(start, end)
        try:
            fraction = definition.year_fraction(start, end, **options)
            reverse_fraction = definition.year_fraction(end, start, **options)
            days = definition.day_count(start, end, **count_opts)
            reverse_days = definition.day_count(end, start, **count_opts)
            same = definition.year_fraction(start, start, **options)
        except ValueError as exc:
            if report_rejections:
                note("rejected", start, end, f"{type(exc).__name__}: {exc}")
            continue
        except Exception as exc:  # noqa: BLE001 - reported as an issue, not swallowed
            note("error", start, end, f"{type(exc).__name__}: {exc}")
            continue
        if not isinstance(fraction, Decimal):
            note("type", start, end, f"year_fraction returned {type(fraction).__name__}, not Decimal")
            continue
        if same != 0:
            note("zero", start, start, f"same-date fraction is {same}, not 0")
        if reverse_fraction != -fraction or reverse_days != -days:
            note("antisymmetric", start, end,
                 f"forward ({days}, {fraction}) vs reversed ({reverse_days}, {reverse_fraction})")
        for (a, b), frac, num in (((start, end), fraction, days),
                                  ((end, start), reverse_fraction, reverse_days)):
            if (frac > 0) != (num > 0) or (frac < 0) != (num < 0):
                note("sign", a, b, f"fraction {frac} and numerator {num} disagree in sign")
    return tuple(issues)


def validate_registry(
    registry: DayCountRegistry = DEFAULT_REGISTRY,
) -> tuple[DayCountIssue | DayCountValidationError, ...]:
    """Audit every definition: signature shape and lookup by its own id.

    Behavioural checks run only for conventions with no required inputs,
    because the right calendar or reference periods cannot be guessed.
    Samples a calculator rejects with ``ValueError`` are not reported.
    """
    problems: list[DayCountIssue | DayCountValidationError] = []
    for definition in registry.list_conventions():
        try:
            validate_definition(definition)
            if registry.get(definition.convention_id) is not definition:
                raise DayCountValidationError(
                    "Lookup by convention_id returns a different definition",
                    convention_id=definition.convention_id,
                )
        except DayCountValidationError as exc:
            problems.append(exc)
            continue
        if not _accepted(definition.year_fraction)[2]:
            problems.extend(
                check_calculator(definition, registry=registry, report_rejections=False)
            )
    return tuple(problems)

