"""Notation profiles controlling accepted prompt grammars and disambiguation rules."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType

from ..enums import TenorType
from ..exceptions import InvalidPromptCodeError, UnsupportedNotationError
from .enums import TenorClassification, YearResolutionPolicy


@dataclass(frozen=True, slots=True)
class PromptNotationProfile:
    """Explicit grammar, ambiguity preference, and year policy profile for prompt parsing."""

    profile_id: str
    allowed_tenor_types: frozenset[TenorType | TenorClassification]
    allowed_year_lengths: tuple[int, ...] = (1, 2, 4)
    case_sensitive: bool = False
    accepted_separators: tuple[str, ...] = ("", "-", "/", " ")
    aliases: Mapping[str, str] = field(default_factory=dict)
    year_resolution_policy: YearResolutionPolicy = YearResolutionPolicy.NEAREST_YEAR
    exchange_id: str | None = None
    product_id: str | None = None
    effective_from: date = date(1900, 1, 1)
    effective_to: date | None = None
    numeric_format: str = (
        "yyyymm"  # "yyyymm" | "mmyyyy" | "yymm" | "china_ym" | "strict"
    )
    prefer_relative_for_ambiguous: bool = True

    def __post_init__(self) -> None:
        if type(self.profile_id) is not str or not self.profile_id.strip():
            raise InvalidPromptCodeError("profile_id must be a non-empty string.")
        object.__setattr__(self, "profile_id", self.profile_id.strip().upper())
        types_set = frozenset(self.allowed_tenor_types)
        if not types_set:
            raise InvalidPromptCodeError("allowed_tenor_types cannot be empty.")
        object.__setattr__(self, "allowed_tenor_types", types_set)
        lengths = tuple(self.allowed_year_lengths)
        if not lengths or any(
            type(x) is not int or x not in (1, 2, 4) for x in lengths
        ):
            raise InvalidPromptCodeError(
                "allowed_year_lengths must contain 1, 2, and/or 4."
            )
        object.__setattr__(self, "allowed_year_lengths", lengths)
        if type(self.case_sensitive) is not bool:
            raise InvalidPromptCodeError("case_sensitive must be a bool.")
        object.__setattr__(self, "accepted_separators", tuple(self.accepted_separators))
        if not isinstance(self.aliases, Mapping):
            raise InvalidPromptCodeError("aliases must be a mapping.")
        object.__setattr__(
            self,
            "aliases",
            MappingProxyType({str(k).upper(): str(v) for k, v in self.aliases.items()}),
        )
        object.__setattr__(
            self,
            "year_resolution_policy",
            YearResolutionPolicy.from_wire(self.year_resolution_policy),
        )
        if self.effective_to is not None and self.effective_to <= self.effective_from:
            raise InvalidPromptCodeError(
                "Profile effective_to must follow effective_from."
            )


STANDARD_FUTURES = PromptNotationProfile(
    profile_id="STANDARD_FUTURES",
    allowed_tenor_types=frozenset(
        {
            TenorType.MONTHLY,
            TenorType.QUARTERLY,
            TenorType.ANNUAL,
            TenorClassification.MONTHLY,
            TenorClassification.QUARTERLY,
        }
    ),
    allowed_year_lengths=(1, 2, 4),
    case_sensitive=False,
    numeric_format="yyyymm",
    prefer_relative_for_ambiguous=False,  # In standard futures, M1 -> Jun x1, H1 -> Mar x1 unless explicitly relative!
)

ISO_TEMPORAL = PromptNotationProfile(
    profile_id="ISO_TEMPORAL",
    allowed_tenor_types=frozenset(
        {
            TenorType.DAILY,
            TenorType.WEEKLY,
            TenorType.MONTHLY,
            TenorType.QUARTERLY,
            TenorType.ANNUAL,
            TenorClassification.DAILY,
            TenorClassification.WEEKLY,
            TenorClassification.MONTHLY,
            TenorClassification.QUARTERLY,
            TenorClassification.CALENDAR_YEAR,
            TenorClassification.CUSTOM_PERIOD,
            TenorClassification.INTRADAY,
        }
    ),
    allowed_year_lengths=(4,),
    case_sensitive=True,
    accepted_separators=("-", "/"),
    year_resolution_policy=YearResolutionPolicy.STRICT,
    numeric_format="yyyymm",
    prefer_relative_for_ambiguous=True,
)

ENERGY_EUROPE = PromptNotationProfile(
    profile_id="ENERGY_EUROPE",
    allowed_tenor_types=frozenset(
        {
            TenorType.DAILY,
            TenorType.WEEKLY,
            TenorType.MONTHLY,
            TenorType.QUARTERLY,
            TenorType.SEASONAL,
            TenorType.ANNUAL,
            TenorClassification.HOURLY,
            TenorClassification.DAILY,
            TenorClassification.WEEKEND,
            TenorClassification.WEEKLY,
            TenorClassification.MONTHLY,
            TenorClassification.QUARTERLY,
            TenorClassification.HALF_YEARLY,
            TenorClassification.SEASONAL,
            TenorClassification.CALENDAR_YEAR,
            TenorClassification.GAS_YEAR,
            TenorClassification.RELATIVE,
            TenorClassification.CONTRACT_STRIP,
        }
    ),
    allowed_year_lengths=(1, 2, 4),
    case_sensitive=False,
    aliases={"DA": "D+1", "WKND": "WE", "WEEKEND": "WE", "TOD": "D+0", "TOM": "D+1"},
    numeric_format="yyyymm",
    prefer_relative_for_ambiguous=True,
)

ENERGY_NORTH_AMERICA = PromptNotationProfile(
    profile_id="ENERGY_NORTH_AMERICA",
    allowed_tenor_types=frozenset(
        {
            TenorType.DAILY,
            TenorType.WEEKLY,
            TenorType.MONTHLY,
            TenorType.QUARTERLY,
            TenorType.SEASONAL,
            TenorType.ANNUAL,
            TenorClassification.HOURLY,
            TenorClassification.DAILY,
            TenorClassification.WEEKEND,
            TenorClassification.WEEKLY,
            TenorClassification.MONTHLY,
            TenorClassification.QUARTERLY,
            TenorClassification.HALF_YEARLY,
            TenorClassification.SEASONAL,
            TenorClassification.CALENDAR_YEAR,
            TenorClassification.GAS_YEAR,
            TenorClassification.RELATIVE,
            TenorClassification.CONTRACT_STRIP,
        }
    ),
    allowed_year_lengths=(1, 2, 4),
    case_sensitive=False,
    aliases={"DA": "D+1", "BALMO": "BOM"},
    numeric_format="yyyymm",
    prefer_relative_for_ambiguous=True,
)

CHINA_MONTHLY = PromptNotationProfile(
    profile_id="CHINA_MONTHLY",
    allowed_tenor_types=frozenset({TenorType.MONTHLY, TenorClassification.MONTHLY}),
    allowed_year_lengths=(2, 4),
    case_sensitive=False,
    numeric_format="yymm",  # e.g. 2712 -> 2027-12 (standard SHFE/DCE/CZCE/INE/GFEX YYMM)
    prefer_relative_for_ambiguous=False,
)

LME_PROMPTS = PromptNotationProfile(
    profile_id="LME_PROMPTS",
    allowed_tenor_types=frozenset(
        {
            TenorType.DAILY,
            TenorType.WEEKLY,
            TenorType.MONTHLY,
            TenorType.QUARTERLY,
            TenorType.IRREGULAR,
            TenorClassification.DAILY,
            TenorClassification.WEEKLY,
            TenorClassification.MONTHLY,
            TenorClassification.QUARTERLY,
            TenorClassification.IRREGULAR_PROMPT,
            TenorClassification.RELATIVE,
        }
    ),
    allowed_year_lengths=(2, 4),
    case_sensitive=False,
    aliases={"CASH": "CASH", "3M": "3M", "TOM": "TOM"},
    exchange_id="EXCHANGE.LME",
    numeric_format="yyyymm",
    prefer_relative_for_ambiguous=True,
)

AGRICULTURAL_CYCLES = PromptNotationProfile(
    profile_id="AGRICULTURAL_CYCLES",
    allowed_tenor_types=frozenset(
        {
            TenorType.MONTHLY,
            TenorType.ANNUAL,
            TenorClassification.MONTHLY,
            TenorClassification.CROP_YEAR,
            TenorClassification.MARKETING_YEAR,
        }
    ),
    allowed_year_lengths=(1, 2, 4),
    case_sensitive=False,
    numeric_format="yyyymm",
    prefer_relative_for_ambiguous=False,
)

ENVIRONMENTAL_VINTAGES = PromptNotationProfile(
    profile_id="ENVIRONMENTAL_VINTAGES",
    allowed_tenor_types=frozenset(
        {
            TenorType.MONTHLY,
            TenorType.QUARTERLY,
            TenorType.ANNUAL,
            TenorClassification.MONTHLY,
            TenorClassification.QUARTERLY,
            TenorClassification.ANNUAL if False else TenorClassification.CALENDAR_YEAR,
            TenorClassification.COMPLIANCE_YEAR,
            TenorClassification.VINTAGE,
        }
    ),
    allowed_year_lengths=(2, 4),
    case_sensitive=False,
    numeric_format="yyyymm",
    prefer_relative_for_ambiguous=True,
)

UNIVERSAL_PROFILE = PromptNotationProfile(
    profile_id="UNIVERSAL",
    allowed_tenor_types=frozenset(TenorClassification),
    allowed_year_lengths=(1, 2, 4),
    case_sensitive=False,
    numeric_format="yyyymm",
    prefer_relative_for_ambiguous=True,
)


DEFAULT_PROFILES: dict[str, PromptNotationProfile] = {
    p.profile_id: p
    for p in (
        UNIVERSAL_PROFILE,
        STANDARD_FUTURES,
        ISO_TEMPORAL,
        ENERGY_EUROPE,
        ENERGY_NORTH_AMERICA,
        CHINA_MONTHLY,
        LME_PROMPTS,
        AGRICULTURAL_CYCLES,
        ENVIRONMENTAL_VINTAGES,
    )
}


def get_notation_profile(
    profile: str | PromptNotationProfile | None = None,
    *,
    extra_profiles: Mapping[str, PromptNotationProfile] | None = None,
) -> PromptNotationProfile:
    if profile is None:
        return UNIVERSAL_PROFILE
    if isinstance(profile, PromptNotationProfile):
        return profile
    if type(profile) is not str or not profile.strip():
        raise UnsupportedNotationError(
            f"Unsupported notation profile selector {profile!r}."
        )
    key = profile.strip().upper()
    if extra_profiles and key in extra_profiles:
        return extra_profiles[key]
    if key in DEFAULT_PROFILES:
        return DEFAULT_PROFILES[key]
    if key == "DESK_CUSTOM":
        return PromptNotationProfile(
            profile_id="DESK_CUSTOM",
            allowed_tenor_types=frozenset(TenorClassification),
            allowed_year_lengths=(1, 2, 4),
            case_sensitive=False,
        )
    raise UnsupportedNotationError(f"Unknown prompt notation profile {profile!r}.")


__all__ = (
    "AGRICULTURAL_CYCLES",
    "CHINA_MONTHLY",
    "DEFAULT_PROFILES",
    "ENERGY_EUROPE",
    "ENERGY_NORTH_AMERICA",
    "ENVIRONMENTAL_VINTAGES",
    "ISO_TEMPORAL",
    "LME_PROMPTS",
    "STANDARD_FUTURES",
    "UNIVERSAL_PROFILE",
    "PromptNotationProfile",
    "get_notation_profile",
)
