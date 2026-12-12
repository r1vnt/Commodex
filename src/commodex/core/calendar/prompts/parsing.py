"""Candidate-generating prompt code parser with context-aware bounded LRU cache."""

from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from threading import RLock
from typing import Any

from ..enums import TenorType
from ..exceptions import (
    AmbiguousPromptCodeError,
    InvalidPromptCodeError,
    InvalidTenorError,
    MissingResolutionContextError,
    UnsupportedNotationError,
)
from ..tenors import (
    CalendarYear,
    ComplianceYear,
    ContractStrip,
    CropYear,
    CustomTenor,
    DailyTenor,
    GasYear,
    IntradayTenor,
    ISOWeek,
    MultiYear,
    PromptDateTenor,
    RelativeTenor,
    Season,
    VintageYear,
    YearHalf,
    compare_tenors,
    generate_contract_strip,
    tenor_classification,
)
from ..types import CalendarProvenance, UTCTimestamp, YearMonth, YearQuarter
from .enums import (
    AnchorType,
    FuturesMonthCode,
    TenorClassification,
    YearResolutionPolicy,
)
from .month_codes import _ABBR_TO_MONTH, _FULL_NAME_TO_MONTH
from .profiles import PromptNotationProfile, get_notation_profile
from .year_codes import YearResolutionContext, resolve_contract_year


@dataclass(frozen=True, slots=True)
class PromptParseResult:
    """Structured parse output recording canonical tenor, candidates, and disambiguation trace."""

    original_input: str
    normalised_input: str
    tenor: Any
    notation_profile: str
    resolution_context: YearResolutionContext | None
    candidates: tuple[Any, ...]
    warnings: tuple[str, ...]
    is_ambiguous: bool
    provenance: CalendarProvenance | None = None


_FUTURE_CODE_RE = re.compile(r"^([FGHJKMNQUVXZfghjkmnquvxz])[- ]?(\d{1,4})$")
_ISO_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_ISO_HOUR_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[ T]([Hh])(\d{1,2})$")
_ISO_DT_MIN_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})$")
_ISO_WEEK_RE = re.compile(r"^(\d{4})-?[Ww](\d{1,2})$")
_ALT_WEEK_RE = re.compile(r"^[Ww](\d{1,2})[- ](\d{1,4})$")
_DAY_MONTH_YEAR_RE = re.compile(r"^(\d{1,2})[- ]?([A-Za-z]{3,9})[- ]?(\d{1,4})$")
_MONTH_YEAR_RE = re.compile(r"^([A-Za-z]{3,9})[- ]?(\d{1,4})$")
_Q_PREFIX_RE = re.compile(r"^[Qq]([1-4])[- ]?(\d{1,4})$")
_Q_SUFFIX_RE = re.compile(r"^(\d{1,4})[- ]?[Qq]([1-4])$")
_Q_NUM_RE = re.compile(r"^([1-4])[Qq][- ]?(\d{1,4})$")
_HALF_PREFIX_RE = re.compile(r"^[Hh]([1-2])[- ]?(\d{1,4})$")
_HALF_SUFFIX_RE = re.compile(r"^(\d{1,4})[- ]?[Hh]([1-2])$")
_SEASON_RE = re.compile(
    r"^(SUM|SUMMER|WIN|WINTER|INJ|INJECTION|WITHDRAWAL)[- ]?(\d{1,4})(?:/(\d{2}))?$",
    re.IGNORECASE,
)
_CAL_RE = re.compile(r"^(CAL|CY)[- ]?(\d{1,4})$", re.IGNORECASE)
_MULTI_CAL_RE = re.compile(r"^(?:CAL|CY)[- ]?(\d{4})[-/–](\d{4})$", re.IGNORECASE)
_GAS_YEAR_RE = re.compile(r"^GY[- ]?(\d{1,4})(?:/(\d{2}))?$", re.IGNORECASE)
_VINTAGE_RE = re.compile(r"^(?:VINTAGE|VNT|V)[- ]?(\d{4})$", re.IGNORECASE)
_REL_M_RE = re.compile(r"^[Mm]([+-]?\d+)$")
_REL_Q_RE = re.compile(r"^[Qq]([+-]\d+|[0-4])$")
_REL_CAL_RE = re.compile(r"^(?:CAL|CY)([+-]\d+)$", re.IGNORECASE)
_REL_D_RE = re.compile(r"^[Dd]([+-]\d+)$")
_ROLLING_M_RE = re.compile(r"^(\d+)[Mm]$")
_ROLLING_W_RE = re.compile(r"^(\d+)[Ww]$")
_NUMERIC_6_RE = re.compile(r"^(\d{6})$")
_NUMERIC_4_RE = re.compile(r"^(\d{4})$")
_RANGE_SLASH_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})/(\d{4}-\d{2}-\d{2})$")

_PARSE_CACHE: OrderedDict[tuple, PromptParseResult] = OrderedDict()
_PARSE_CACHE_LOCK = RLock()
_MAX_CACHE_SIZE = 4096


def _effective_year_ctx(
    context: YearResolutionContext | None,
    profile: PromptNotationProfile,
    reference_date: date | None,
    as_of: datetime | UTCTimestamp | None,
    contract_month: int | None = None,
) -> YearResolutionContext | None:
    if context is not None:
        updates: dict[str, Any] = {}
        if reference_date is not None and context.reference_date is None:
            updates["reference_date"] = reference_date
        if as_of is not None and context.as_of is None:
            updates["as_of"] = as_of
        if contract_month is not None and context.contract_month is None:
            updates["contract_month"] = contract_month
        return replace(context, **updates) if updates else context
    if (
        reference_date is not None
        or as_of is not None
        or profile.year_resolution_policy != YearResolutionPolicy.NEAREST_YEAR
    ):
        return YearResolutionContext(
            reference_date=reference_date,
            policy=profile.year_resolution_policy,
            as_of=as_of,
            product_id=profile.product_id,
            contract_month=contract_month,
        )
    return None


def _resolve_y(
    digits: str,
    profile: PromptNotationProfile,
    ctx: YearResolutionContext | None,
    reference_date: date | None,
    contract_month: int | None = None,
) -> int:
    if len(digits) not in profile.allowed_year_lengths:
        raise UnsupportedNotationError(
            f"Year token {digits!r} length {len(digits)} disallowed by notation profile {profile.profile_id}."
        )
    if len(digits) == 4:
        return resolve_contract_year(digits)  # type: ignore[return-value]
    eff = _effective_year_ctx(ctx, profile, reference_date, None, contract_month)
    if eff is None:
        raise MissingResolutionContextError(
            f"Resolving abbreviated year {digits!r} requires a YearResolutionContext or reference_date."
        )
    resolved = resolve_contract_year(digits, context=eff, contract_month=contract_month)
    if isinstance(resolved, tuple):
        raise MissingResolutionContextError(
            f"Abbreviated year {digits!r} returned multiple candidates under RETURN_CANDIDATES."
        )
    return resolved


def _normalise_expected(
    expected_tenor_type: TenorType | TenorClassification | str | None,
) -> TenorClassification | None:
    if expected_tenor_type is None:
        return None
    if isinstance(expected_tenor_type, TenorClassification):
        return expected_tenor_type
    if isinstance(expected_tenor_type, TenorType):
        mapping = {
            TenorType.DAILY: TenorClassification.DAILY,
            TenorType.WEEKLY: TenorClassification.WEEKLY,
            TenorType.MONTHLY: TenorClassification.MONTHLY,
            TenorType.QUARTERLY: TenorClassification.QUARTERLY,
            TenorType.SEASONAL: TenorClassification.SEASONAL,
            TenorType.ANNUAL: TenorClassification.CALENDAR_YEAR,
            TenorType.IRREGULAR: TenorClassification.IRREGULAR_PROMPT,
        }
        return mapping[expected_tenor_type]
    if type(expected_tenor_type) is str:
        try:
            return TenorClassification.from_wire(expected_tenor_type)
        except ValueError:
            return _normalise_expected(TenorType.from_wire(expected_tenor_type))
    raise InvalidTenorError(f"Unsupported expected_tenor_type {expected_tenor_type!r}.")


def _is_type_allowed(candidate: Any, profile: PromptNotationProfile) -> bool:
    kind = tenor_classification(candidate)
    if kind in profile.allowed_tenor_types:
        return True
    base = kind.to_base_tenor_type()
    return base in profile.allowed_tenor_types


def _generate_candidates(
    text: str,
    profile: PromptNotationProfile,
    ctx: YearResolutionContext | None,
    reference_date: date | None,
) -> tuple[list[tuple[Any, str | None]], list[str]]:
    raw = text.strip()
    token = profile.aliases.get(raw.upper(), raw)
    candidates: list[tuple[Any, str | None]] = []
    warnings: list[str] = []

    def add(item: Any, warn: str | None = None) -> None:
        if item not in [c for c, _ in candidates]:
            candidates.append((item, warn))

    # Exact absolute intraday windows share the native tenor grammar. Offsets
    # are mandatory so parsing never guesses a local timezone or DST fold.
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T[^/]+/\d{4}-\d{2}-\d{2}T[^/]+", token):
        try:
            start_text, end_text = token.split("/")
            start = datetime.fromisoformat(start_text)
            end = datetime.fromisoformat(end_text)
            if start.utcoffset() is None or end.utcoffset() is None or start >= end:
                raise ValueError(
                    "Absolute intraday windows require offsets and increasing instants."
                )
            add(IntradayTenor(UTCTimestamp(start), UTCTimestamp(end)))
            return candidates, warnings
        except ValueError as err:
            raise InvalidPromptCodeError(
                f"Invalid absolute intraday period {text!r}."
            ) from err

    # 1. Explicit slash custom period 2027-01-01/2027-04-01
    m = _RANGE_SLASH_RE.match(token)
    if m:
        try:
            s = date.fromisoformat(m.group(1))
            e = date.fromisoformat(m.group(2))
            add(CustomTenor(s, e, label=token))
            return candidates, warnings
        except ValueError as err:
            raise InvalidPromptCodeError(
                f"Invalid custom date range {text!r}."
            ) from err

    # 2. Explicit strip with hyphen (e.g. Jan27-Mar27, F27-H27)
    if (
        "-" in token
        and not _ISO_MONTH_RE.match(token)
        and not _ISO_DATE_RE.match(token)
        and not _ISO_WEEK_RE.match(token)
        and not _Q_PREFIX_RE.match(token)
        and not _HALF_PREFIX_RE.match(token)
        and not _SEASON_RE.match(token)
        and not _MULTI_CAL_RE.match(token)
    ):
        parts = [p.strip() for p in token.split("-") if p.strip()]
        if len(parts) == 2 and not parts[0].isdigit() and not parts[1].isdigit():
            left_res = _generate_candidates(parts[0], profile, ctx, reference_date)[0]
            right_res = _generate_candidates(parts[1], profile, ctx, reference_date)[0]
            if left_res and right_res:
                lt = left_res[0][0]
                rt = right_res[0][0]
                if isinstance(lt, YearMonth) and isinstance(rt, YearMonth):
                    if compare_tenors(lt, rt) > 0:
                        raise InvalidPromptCodeError(
                            f"Strip start {lt} exceeds strip end {rt}."
                        )
                    span_comps = []
                    cur = lt
                    while cur <= rt:
                        span_comps.append(cur)
                        if cur == YearMonth(9999, 12):
                            break
                        cur = cur.offset(1)
                    add(
                        generate_contract_strip(
                            span_comps,
                            strip_id=token,
                            require_contiguous=True,
                            is_standardised=True,
                        )
                    )
                    return candidates, warnings

    # 3. ISO / Intraday / Hourly / Daily dates
    m = _ISO_HOUR_RE.match(token)
    if m:
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        add(IntradayTenor.hour_block(d, int(m.group(5))))
        return candidates, warnings

    m = _ISO_DT_MIN_RE.match(token)
    if m:
        from ..constants import UTC_TZ

        dt_start = datetime(
            int(m.group(1)),
            int(m.group(2)),
            int(m.group(3)),
            int(m.group(4)),
            int(m.group(5)),
            tzinfo=UTC_TZ,
        )
        s_utc = UTCTimestamp(dt_start)
        add(
            IntradayTenor(
                s_utc,
                UTCTimestamp(s_utc.value + timedelta(hours=1)),
                classification=TenorClassification.INTRADAY,
            )
        )
        return candidates, warnings

    m = _ISO_DATE_RE.match(token)
    if m:
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError as err:
            raise InvalidPromptCodeError(
                f"Invalid calendar date in prompt {text!r}."
            ) from err
        add(DailyTenor(d))
        return candidates, warnings

    m = _DAY_MONTH_YEAR_RE.match(token)
    if m:
        day_n = int(m.group(1))
        mon_tok = m.group(2).lower()
        mon_n = _ABBR_TO_MONTH.get(mon_tok) or _FULL_NAME_TO_MONTH.get(mon_tok)
        if mon_n is not None:
            yr = _resolve_y(
                m.group(3), profile, ctx, reference_date, contract_month=mon_n
            )
            try:
                add(DailyTenor(date(yr, mon_n, day_n)))
            except ValueError as err:
                raise InvalidPromptCodeError(
                    f"Invalid calendar day {day_n} for {yr}-{mon_n:02d}."
                ) from err
            return candidates, warnings

    # 4. Known exact named relative/rolling keywords
    up = token.upper()
    if up == "CASH":
        add(
            RelativeTenor(
                TenorClassification.IRREGULAR_PROMPT,
                0,
                anchor_type=AnchorType.PROMPT_DATE,
                product_id=profile.product_id,
                notation_profile=profile.profile_id,
                symbol="CASH",
            )
        )
    elif up == "TOM":
        add(
            RelativeTenor(
                TenorClassification.DAILY,
                1,
                anchor_type=AnchorType.BUSINESS_DATE,
                product_id=profile.product_id,
                notation_profile=profile.profile_id,
                symbol="TOM",
            )
        )
    elif up in {"DA", "DAY AHEAD", "DAY_AHEAD"}:
        add(
            RelativeTenor(
                TenorClassification.DAILY,
                1,
                anchor_type=AnchorType.BUSINESS_DATE,
                notation_profile=profile.profile_id,
                symbol="DA",
            )
        )
    elif up in {"TOD", "WD", "WITHIN DAY", "WITHIN_DAY"}:
        add(
            RelativeTenor(
                TenorClassification.DAILY,
                0,
                anchor_type=AnchorType.BUSINESS_DATE,
                notation_profile=profile.profile_id,
                symbol=up.replace(" ", "_"),
            )
        )
    elif up in {"WE", "WEEKEND"}:
        add(
            RelativeTenor(
                TenorClassification.WEEKEND,
                0,
                anchor_type=AnchorType.CALENDAR_DATE,
                notation_profile=profile.profile_id,
                symbol="WE",
            )
        )
    elif up == "BOM":
        add(
            RelativeTenor(
                TenorClassification.CUSTOM_PERIOD,
                0,
                anchor_type=AnchorType.CALENDAR_MONTH,
                notation_profile=profile.profile_id,
                symbol="BOM",
            )
        )
    elif up in {"FRONT", "PROMPT"}:
        add(
            RelativeTenor(
                TenorClassification.MONTHLY,
                1,
                anchor_type=AnchorType.ACTIVE_CONTRACT,
                product_id=profile.product_id,
                notation_profile=profile.profile_id,
                symbol=up,
            )
        )
    elif up == "NEXT":
        add(
            RelativeTenor(
                TenorClassification.MONTHLY,
                2,
                anchor_type=AnchorType.ACTIVE_CONTRACT,
                product_id=profile.product_id,
                notation_profile=profile.profile_id,
                symbol="NEXT",
            )
        )

    # 5. Relative numeric offsets (M0, M1, Q0, Q+1, CAL+1, D+1, 3M, 3W)
    m = _REL_D_RE.match(token)
    if m:
        add(
            RelativeTenor(
                TenorClassification.DAILY,
                int(m.group(1)),
                anchor_type=AnchorType.BUSINESS_DATE,
                notation_profile=profile.profile_id,
                symbol=up,
            )
        )

    m = _REL_CAL_RE.match(token)
    if m:
        add(
            RelativeTenor(
                TenorClassification.CALENDAR_YEAR,
                int(m.group(1)),
                anchor_type=AnchorType.CALENDAR_DATE,
                notation_profile=profile.profile_id,
                symbol=up,
            )
        )

    m = _ROLLING_M_RE.match(token)
    if m:
        off = int(m.group(1))
        if profile.profile_id == "LME_PROMPTS":
            add(
                RelativeTenor(
                    TenorClassification.IRREGULAR_PROMPT,
                    off,
                    anchor_type=AnchorType.PROMPT_DATE,
                    product_id=profile.product_id,
                    notation_profile=profile.profile_id,
                    symbol=up,
                ),
                "Interpreted rolling code under LME prompt convention; may differ from strip length or monthly ordinal.",
            )
            add(
                RelativeTenor(
                    TenorClassification.MONTHLY,
                    off,
                    anchor_type=AnchorType.ELIGIBLE_CONTRACT,
                    product_id=profile.product_id,
                    notation_profile=profile.profile_id,
                    symbol=up,
                )
            )
        else:
            add(
                RelativeTenor(
                    TenorClassification.IRREGULAR_PROMPT,
                    off,
                    anchor_type=AnchorType.PROMPT_DATE,
                    product_id=profile.product_id,
                    notation_profile=profile.profile_id,
                    symbol=up,
                ),
                f"{token!r} can mean {off}-month rolling prompt or {off}-month listed contract/strip.",
            )
            add(
                RelativeTenor(
                    TenorClassification.MONTHLY,
                    off,
                    anchor_type=AnchorType.ELIGIBLE_CONTRACT,
                    product_id=profile.product_id,
                    notation_profile=profile.profile_id,
                    symbol=up,
                )
            )

    m = _ROLLING_W_RE.match(token)
    if m:
        add(
            RelativeTenor(
                TenorClassification.WEEKLY,
                int(m.group(1)),
                anchor_type=AnchorType.PROMPT_DATE,
                product_id=profile.product_id,
                notation_profile=profile.profile_id,
                symbol=up,
            )
        )

    m = _REL_M_RE.match(token)
    if m:
        raw_num = m.group(1)
        off = int(raw_num)
        anchor = (
            AnchorType.CALENDAR_MONTH
            if off == 0 or raw_num.startswith(("+", "-"))
            else AnchorType.ELIGIBLE_CONTRACT
        )
        rel = RelativeTenor(
            TenorClassification.MONTHLY,
            off,
            anchor_type=anchor,
            product_id=profile.product_id,
            notation_profile=profile.profile_id,
            symbol=up,
        )
        # Note M1 (exact 1 digit without sign) is ALSO June + year ending in 1!
        is_ambig_future = raw_num.isdigit() and len(raw_num) in (1, 2, 4)
        if is_ambig_future:
            warnings.append(
                f"Input {token!r} is ambiguous between RelativeTenor({off}M) and FuturesMonthCode M (June)."
            )
            fut_cand = None
            try:
                yr = _resolve_y(raw_num, profile, ctx, reference_date, contract_month=6)
                fut_cand = YearMonth(yr, 6)
            except (MissingResolutionContextError, UnsupportedNotationError):
                fut_cand = None
            if profile.prefer_relative_for_ambiguous:
                add(rel)
                if fut_cand is not None:
                    add(fut_cand)
            else:
                if fut_cand is not None:
                    add(fut_cand)
                add(rel)
        else:
            add(rel)

    m = _REL_Q_RE.match(token)
    if m:
        raw_num = m.group(1)
        off = int(raw_num)
        anchor = (
            AnchorType.CALENDAR_DATE
            if off == 0 or raw_num.startswith(("+", "-"))
            else AnchorType.ELIGIBLE_CONTRACT
        )
        rel_q = RelativeTenor(
            TenorClassification.QUARTERLY,
            off,
            anchor_type=anchor,
            product_id=profile.product_id,
            notation_profile=profile.profile_id,
            symbol=up,
        )
        is_ambig_q = raw_num.isdigit() and len(raw_num) == 1
        if is_ambig_q:
            warnings.append(
                f"Input {token!r} is ambiguous between RelativeTenor(Q{off}) and FuturesMonthCode Q (August)."
            )
            fut_cand = None
            try:
                yr = _resolve_y(raw_num, profile, ctx, reference_date, contract_month=8)
                fut_cand = YearMonth(yr, 8)
            except (MissingResolutionContextError, UnsupportedNotationError):
                fut_cand = None
            if profile.prefer_relative_for_ambiguous:
                add(rel_q)
                if fut_cand is not None:
                    add(fut_cand)
            else:
                if fut_cand is not None:
                    add(fut_cand)
                add(rel_q)
        else:
            add(rel_q)

    # 6. Standard futures month code + year (e.g. Z27, Z2027, Z7, H1 -> checked below)
    m = _FUTURE_CODE_RE.match(token)
    if m:
        code_char, yr_digits = m.group(1), m.group(2)
        if profile.case_sensitive and code_char != code_char.upper():
            raise InvalidPromptCodeError(
                f"Lowercase futures code {text!r} rejected under case-sensitive profile {profile.profile_id}."
            )
        mc = FuturesMonthCode.from_code(code_char.upper())
        # H1/H2 (March + single digit) is also ambiguous with half-year relative? Wait: H1 is Half 1 without year vs March x1!
        yr = _resolve_y(
            yr_digits, profile, ctx, reference_date, contract_month=mc.month_number
        )
        ym = YearMonth(yr, mc.month_number)
        if (
            mc == FuturesMonthCode.MARCH
            and yr_digits in {"1", "2"}
            and len(yr_digits) == 1
        ):
            warnings.append(
                f"Input {token!r} is ambiguous between March year ending in {yr_digits} and Half-Year {yr_digits} ordinal."
            )
            rel_h = RelativeTenor(
                TenorClassification.HALF_YEARLY,
                int(yr_digits),
                anchor_type=AnchorType.CALENDAR_DATE,
                notation_profile=profile.profile_id,
                symbol=up,
            )
            if profile.prefer_relative_for_ambiguous:
                add(rel_h)
                add(ym)
            else:
                add(ym)
                add(rel_h)
        else:
            add(ym)

    # 7. ISO year-month 2027-12
    m = _ISO_MONTH_RE.match(token)
    if m:
        yr = _resolve_y(
            m.group(1), profile, ctx, reference_date, contract_month=int(m.group(2))
        )
        add(YearMonth(yr, int(m.group(2))))

    # 8. Month-name + year: Dec27, December 2027, DEC-2027
    m = _MONTH_YEAR_RE.match(token)
    if m and not _SEASON_RE.match(token):
        mon_tok = m.group(1).lower()
        mon_n = _ABBR_TO_MONTH.get(mon_tok) or _FULL_NAME_TO_MONTH.get(mon_tok)
        if mon_n is not None:
            if profile.case_sensitive:
                from ..constants import MONTH_ABBREVIATIONS, MONTH_NAMES

                valid_tokens = {
                    MONTH_ABBREVIATIONS[mon_n],
                    MONTH_ABBREVIATIONS[mon_n].upper(),
                    MONTH_NAMES[mon_n],
                    MONTH_NAMES[mon_n].upper(),
                }
                if m.group(1) not in valid_tokens:
                    raise InvalidPromptCodeError(
                        f"Month token casing {m.group(1)!r} rejected under case-sensitive profile."
                    )
            yr = _resolve_y(
                m.group(2), profile, ctx, reference_date, contract_month=mon_n
            )
            add(YearMonth(yr, mon_n))

    # 9. Numeric 6-digit (202712 vs 122027) and 4-digit (2712 vs CAL2027?)
    m = _NUMERIC_6_RE.match(token)
    if m:
        s = m.group(1)
        ym_first_valid = 1 <= int(s[4:6]) <= 12 and int(s[:4]) >= 1900
        mmyyyy_valid = 1 <= int(s[:2]) <= 12 and int(s[2:]) >= 1900
        if profile.numeric_format == "mmyyyy" and mmyyyy_valid:
            add(YearMonth(int(s[2:]), int(s[:2])))
            if ym_first_valid:
                add(YearMonth(int(s[:4]), int(s[4:6])))
                warnings.append(
                    f"Numeric code {text!r} is ambiguous between MMYYYY and YYYYMM."
                )
        elif ym_first_valid:
            add(YearMonth(int(s[:4]), int(s[4:6])))
            if mmyyyy_valid:
                add(YearMonth(int(s[2:]), int(s[:2])))
                warnings.append(
                    f"Numeric code {text!r} is ambiguous between YYYYMM and MMYYYY."
                )
        elif mmyyyy_valid:
            add(YearMonth(int(s[2:]), int(s[:2])))

    m = _NUMERIC_4_RE.match(token)
    if m:
        s = m.group(1)
        if profile.numeric_format in {"yymm", "china_ym"}:
            mm = int(s[2:4])
            if 1 <= mm <= 12:
                yr = _resolve_y(s[:2], profile, ctx, reference_date, contract_month=mm)
                add(YearMonth(yr, mm))
        elif 1 <= int(s[2:4]) <= 12 and profile.profile_id == "UNIVERSAL":
            # Possible YYMM exchange-specific numeric (e.g. 2712)
            yr = _resolve_y(
                s[:2], profile, ctx, reference_date, contract_month=int(s[2:4])
            )
            add(YearMonth(yr, int(s[2:4])))
            warnings.append(
                f"Four-digit numeric {text!r} parsed via YYMM convention; specify profile for clarity."
            )

    # 10. Weekly: 2027-W03, W03-27
    m = _ISO_WEEK_RE.match(token)
    if m:
        yr = _resolve_y(m.group(1), profile, ctx, reference_date)
        add(ISOWeek(yr, int(m.group(2))))

    m = _ALT_WEEK_RE.match(token)
    if m:
        yr = _resolve_y(m.group(2), profile, ctx, reference_date)
        add(ISOWeek(yr, int(m.group(1))))

    # 11. Quarterly: Q1-27, 2027Q1, 2027-Q1, 1Q27
    for q_re, q_first in (
        (_Q_PREFIX_RE, True),
        (_Q_NUM_RE, True),
        (_Q_SUFFIX_RE, False),
    ):
        qm = q_re.match(token)
        if qm:
            q_num = int(qm.group(1) if q_first else qm.group(2))
            yr_str = qm.group(2) if q_first else qm.group(1)
            yr = _resolve_y(
                yr_str, profile, ctx, reference_date, contract_month=(q_num - 1) * 3 + 1
            )
            add(YearQuarter(yr, q_num))

    # 12. Half-yearly: H1-27, H2-2027, 2027H1
    for h_re, h_first in ((_HALF_PREFIX_RE, True), (_HALF_SUFFIX_RE, False)):
        hm = h_re.match(token)
        if hm:
            h_num = int(hm.group(1) if h_first else hm.group(2))
            yr_str = hm.group(2) if h_first else hm.group(1)
            yr = _resolve_y(
                yr_str,
                profile,
                ctx,
                reference_date,
                contract_month=1 if h_num == 1 else 7,
            )
            add(YearHalf(yr, h_num))

    # 13. Seasonal: SUM27, WIN27, Winter 27/28
    m = _SEASON_RE.match(token)
    if m:
        s_name = m.group(1).upper()
        yr_str = m.group(2)
        end_suffix = m.group(3)
        canon = (
            "SUMMER"
            if s_name in {"SUM", "SUMMER"}
            else "WINTER"
            if s_name in {"WIN", "WINTER"}
            else "INJECTION"
            if s_name in {"INJ", "INJECTION"}
            else "WITHDRAWAL"
        )
        cm = 4 if canon in {"SUMMER", "INJECTION"} else 10
        yr = _resolve_y(yr_str, profile, ctx, reference_date, contract_month=cm)
        if end_suffix is not None and (yr + 1) % 100 != int(end_suffix):
            raise InvalidPromptCodeError(
                f"Seasonal span {text!r} end suffix {end_suffix} disagrees with start year {yr}."
            )
        add(Season(yr, canon))
        if canon == "WINTER" and end_suffix is None:
            warnings.append(
                f"Seasonal code {text!r} uses START_YEAR convention ({yr}/{(yr + 1) % 100:02d}); supply SeasonDefinition if END_YEAR applies."
            )

    # 14. Multi-year, Calendar Year, Compliance Year, Gas Year, Vintage
    m = _MULTI_CAL_RE.match(token)
    if m:
        add(MultiYear(int(m.group(1)), int(m.group(2))))

    m = _CAL_RE.match(token)
    if m:
        prefix, yr_str = m.group(1).upper(), m.group(2)
        yr = _resolve_y(yr_str, profile, ctx, reference_date)
        if prefix == "CY":
            warnings.append(
                f"{text!r} can mean CalendarYear, ComplianceYear, or CropYear depending on profile."
            )
            if profile.profile_id == "AGRICULTURAL_CYCLES":
                add(CropYear(yr))
                add(CalendarYear(yr))
            elif profile.profile_id == "ENVIRONMENTAL_VINTAGES":
                add(ComplianceYear(yr))
                add(CalendarYear(yr))
            else:
                add(CalendarYear(yr))
                add(ComplianceYear(yr))
                add(CropYear(yr))
        else:
            add(CalendarYear(yr))

    m = _GAS_YEAR_RE.match(token)
    if m:
        yr = _resolve_y(m.group(1), profile, ctx, reference_date, contract_month=10)
        end_suf = m.group(2)
        if end_suf is not None and (yr + 1) % 100 != int(end_suf):
            raise InvalidPromptCodeError(
                f"Gas year {text!r} end suffix {end_suf} disagrees with start year {yr}."
            )
        add(GasYear(yr))
        if end_suf is None:
            warnings.append(
                f"Gas year {text!r} assumes START_YEAR convention (Oct {yr}..Sep {yr + 1})."
            )

    m = _VINTAGE_RE.match(token)
    if m:
        add(VintageYear(int(m.group(1)), product_id=profile.product_id))

    if not candidates:
        raise InvalidPromptCodeError(
            f"Cannot parse prompt code {text!r} under notation profile {profile.profile_id}."
        )

    return candidates, warnings


def parse_prompt_code(
    text: str,
    *,
    profile: str | PromptNotationProfile | None = None,
    context: YearResolutionContext | None = None,
    reference_date: date | None = None,
    as_of: datetime | UTCTimestamp | None = None,
    policy: YearResolutionPolicy | str | None = None,
    expected_tenor_type: TenorType | TenorClassification | str | None = None,
    strict_ambiguity: bool = False,
    resolve: bool = False,
    calendar: Any = None,
    cycle: Any = None,
    return_result: bool = False,
) -> Any:
    """Parse any prompt code into canonical tenor (or :class:`PromptParseResult`).

    Uses a bounded context-aware cache incorporating notation profile, reference
    date, resolution context, and ``as_of`` so historical year lookups never leak.
    """
    if type(text) is not str or not text.strip():
        raise InvalidPromptCodeError("Prompt code must be a non-empty string.")
    if reference_date is not None and type(reference_date) is not date:
        raise InvalidPromptCodeError(
            "reference_date must be an exact datetime.date or None."
        )
    prof = get_notation_profile(profile)
    exp = _normalise_expected(expected_tenor_type)
    if policy is not None:
        pol_enum = YearResolutionPolicy.from_wire(policy)
        context = (
            replace(context, policy=pol_enum)
            if context is not None
            else YearResolutionContext(
                reference_date=reference_date, policy=pol_enum, as_of=as_of
            )
        )

    as_of_key = (
        None
        if as_of is None
        else (
            as_of.isoformat()
            if isinstance(as_of, UTCTimestamp)
            else UTCTimestamp(as_of).isoformat()
        )
    )
    ctx_key = (
        None
        if context is None
        else (
            context.reference_date,
            context.minimum_year,
            context.maximum_year,
            context.decade,
            context.century,
            context.lookback_years,
            context.lookahead_years,
            context.policy.value,
            context.product_id,
            context.calendar_id,
            None if context.as_of is None else context.as_of.isoformat(),
            context.listed_years,
            context.contract_month,
        )
    )
    cache_key = (
        text,
        prof.profile_id,
        exp.value if exp else None,
        reference_date,
        as_of_key,
        ctx_key,
        strict_ambiguity,
    )

    with _PARSE_CACHE_LOCK:
        cached = _PARSE_CACHE.get(cache_key)
        if cached is not None:
            _PARSE_CACHE.move_to_end(cache_key)
            res = cached
        else:
            res = None

    if res is None:
        raw_cands, warn_list = _generate_candidates(text, prof, context, reference_date)
        # Filter by profile allowed tenor types
        filtered: list[tuple[Any, str | None]] = [
            (c, w) for c, w in raw_cands if _is_type_allowed(c, prof)
        ]
        if not filtered:
            raise UnsupportedNotationError(
                f"Notation {text!r} is valid syntactically ({[type(c).__name__ for c, _ in raw_cands]}), "
                f"but disallowed under profile {prof.profile_id}."
            )
        if exp is not None:
            typed = [
                (c, w)
                for c, w in filtered
                if tenor_classification(c) == exp
                or tenor_classification(c).to_base_tenor_type()
                == exp.to_base_tenor_type()
            ]
            if not typed:
                raise InvalidPromptCodeError(
                    f"Prompt {text!r} did not yield expected tenor type {exp.value!r}."
                )
            filtered = typed

        all_cands = tuple(c for c, _ in filtered)
        for _, w in filtered:
            if w:
                warn_list.append(w)
        is_ambig = len(all_cands) > 1 or bool(warn_list)
        if strict_ambiguity and len(all_cands) > 1:
            raise AmbiguousPromptCodeError(
                f"Prompt code {text!r} is ambiguous across {[type(c).__name__ + ':' + str(c) for c in all_cands]}.",
                details={"candidates": [str(c) for c in all_cands]},
            )

        selected = all_cands[0]
        eff_ctx = _effective_year_ctx(context, prof, reference_date, as_of)
        res = PromptParseResult(
            original_input=text,
            normalised_input=text.strip().upper(),
            tenor=selected,
            notation_profile=prof.profile_id,
            resolution_context=eff_ctx,
            candidates=all_cands,
            warnings=tuple(dict.fromkeys(warn_list)),
            is_ambiguous=is_ambig,
            provenance=None,
        )
        with _PARSE_CACHE_LOCK:
            _PARSE_CACHE[cache_key] = res
            if len(_PARSE_CACHE) > _MAX_CACHE_SIZE:
                _PARSE_CACHE.popitem(last=False)

    if resolve and getattr(res.tenor, "is_relative", False):
        from .resolution import resolve_prompt_code

        resolved_tenor = resolve_prompt_code(
            res.tenor,
            profile=prof,
            context=res.resolution_context,
            reference_date=reference_date,
            as_of=as_of,
            calendar=calendar,
            cycle=cycle,
        )
        res = replace(res, tenor=resolved_tenor)

    return res if return_result else res.tenor


def clear_prompt_parse_cache() -> None:
    with _PARSE_CACHE_LOCK:
        _PARSE_CACHE.clear()


def get_prompt_candidates(text: str, **options) -> tuple[Any, ...]:
    res = parse_prompt_code(
        text, **{**options, "strict_ambiguity": False, "return_result": True}
    )
    return res.candidates


def explain_prompt_resolution(text: str, **options) -> PromptParseResult:
    return parse_prompt_code(text, **{**options, "return_result": True})


def parse_month_code(text: str, **options) -> YearMonth:
    return parse_prompt_code(
        text, expected_tenor_type=TenorClassification.MONTHLY, **options
    )


def parse_year_code(
    text: str, **options
) -> CalendarYear | ComplianceYear | CropYear | GasYear | MultiYear | VintageYear:
    res = parse_prompt_code(text, **options)
    if not isinstance(
        res, (CalendarYear, ComplianceYear, CropYear, GasYear, MultiYear, VintageYear)
    ):
        raise InvalidPromptCodeError(
            f"Expected annual tenor, got {type(res).__name__} for {text!r}."
        )
    return res


def parse_monthly_tenor(text: str, **options) -> YearMonth:
    return parse_prompt_code(
        text, expected_tenor_type=TenorClassification.MONTHLY, **options
    )


def parse_daily_tenor(text: str, **options) -> DailyTenor:
    return parse_prompt_code(
        text, expected_tenor_type=TenorClassification.DAILY, **options
    )


def parse_weekly_tenor(text: str, **options) -> ISOWeek:
    return parse_prompt_code(
        text, expected_tenor_type=TenorClassification.WEEKLY, **options
    )


def parse_quarterly_tenor(text: str, **options) -> YearQuarter:
    return parse_prompt_code(
        text, expected_tenor_type=TenorClassification.QUARTERLY, **options
    )


def parse_seasonal_tenor(text: str, **options) -> Season:
    return parse_prompt_code(
        text, expected_tenor_type=TenorClassification.SEASONAL, **options
    )


def parse_annual_tenor(
    text: str, **options
) -> CalendarYear | GasYear | CropYear | ComplianceYear | MultiYear | VintageYear:
    return parse_year_code(text, **options)


def parse_relative_tenor(text: str, **options) -> RelativeTenor:
    return parse_prompt_code(
        text, expected_tenor_type=TenorClassification.RELATIVE, resolve=False, **options
    )


def parse_irregular_prompt(text: str, **options) -> PromptDateTenor | RelativeTenor:
    return parse_prompt_code(
        text, profile=options.pop("profile", "LME_PROMPTS"), **options
    )


def parse_contract_strip(text: str, **options) -> ContractStrip:
    return parse_prompt_code(
        text, expected_tenor_type=TenorClassification.CONTRACT_STRIP, **options
    )


__all__ = (
    "PromptParseResult",
    "clear_prompt_parse_cache",
    "explain_prompt_resolution",
    "get_prompt_candidates",
    "parse_annual_tenor",
    "parse_contract_strip",
    "parse_daily_tenor",
    "parse_irregular_prompt",
    "parse_month_code",
    "parse_monthly_tenor",
    "parse_prompt_code",
    "parse_quarterly_tenor",
    "parse_relative_tenor",
    "parse_seasonal_tenor",
    "parse_weekly_tenor",
    "parse_year_code",
)
