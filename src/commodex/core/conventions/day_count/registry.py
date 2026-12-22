"""Registry of executable day-count definitions."""

from threading import RLock

from . import actual, actual_actual, business, no_leap, thirty_360 as thirty
from .types import DayCountConvention


_BUILTINS = (
    DayCountConvention("ACT/360", actual.actual_360),
    DayCountConvention("ACT/364", actual.actual_364),
    DayCountConvention("ACT/365 FIXED", actual.actual_365_fixed),
    DayCountConvention("ACT/365.25", actual.actual_365_25),
    DayCountConvention("ACT/365 ACTUAL", actual.actual_365_actual),
    DayCountConvention("ACT/365L", actual.actual_365_leap),
    DayCountConvention("ACT/N", actual.actual_custom),
    DayCountConvention("ACT/ACT ISDA", actual_actual.actual_actual_isda),
    DayCountConvention("ACT/ACT ICMA", actual_actual.actual_actual_icma),
    DayCountConvention("ACT/ACT AFB", actual_actual.actual_actual_afb),
    DayCountConvention("ACT/ACT YEAR", actual_actual.actual_actual_year),
    DayCountConvention("NL/360", no_leap.no_leap_360, no_leap.no_leap_days),
    DayCountConvention("NL/365", no_leap.no_leap_365, no_leap.no_leap_days),
    DayCountConvention("NL/N", no_leap.no_leap_custom, no_leap.no_leap_days),
    DayCountConvention("30/360 ISDA", thirty.thirty_360_isda, thirty._thirty_360_isda_days),
    DayCountConvention("30U/360", thirty.thirty_u_360, thirty._thirty_u_360_days),
    DayCountConvention("30U/360 EOM", thirty.thirty_u_360_eom, thirty._thirty_u_360_eom_days),
    DayCountConvention("30E/360", thirty.thirty_e_360, thirty._thirty_e_360_days),
    DayCountConvention("30E/360 ISDA", thirty.thirty_e_360_isda, thirty._thirty_e_360_isda_days),
    DayCountConvention("30E+/360", thirty.thirty_e_plus_360, thirty._thirty_e_plus_360_days),
    DayCountConvention("30/360 NASD", thirty.thirty_360_nasd, thirty._thirty_360_nasd_days),
    DayCountConvention("30/360 PSA", thirty.thirty_360_psa, thirty._thirty_360_psa_days),
    DayCountConvention("30E/365", thirty.thirty_e_365, thirty._thirty_e_365_days),
    DayCountConvention("BUS/252", business.bus_252, business.business_days),
    DayCountConvention("BUS/N", business.bus_custom, business.business_days),
)
_ALIASES = {"ACT/365 FIXED": ("ACT/365F",), "ACT/365 ACTUAL": ("ACT/365A",)}


def _key(name: str) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Expected a non-empty convention name")
    return " ".join(name.upper().split())


class DayCountRegistry:
    """Isolated, case-insensitive registry preloaded with the standard calculators."""

    def __init__(self):
        self._lock = RLock()
        self._definitions = {}
        for item in _BUILTINS:
            self.register(item, aliases=_ALIASES.get(item.convention_id, ()))

    def register(self, convention: DayCountConvention, *, aliases: tuple[str, ...] = ()) -> None:
        if not isinstance(convention, DayCountConvention) or isinstance(aliases, str):
            raise TypeError("Expected a DayCountConvention and a sequence of aliases")
        keys = tuple(map(_key, (convention.convention_id, *aliases)))
        with self._lock:
            if len(set(keys)) != len(keys) or any(k in self._definitions for k in keys):
                raise ValueError("Duplicate day-count convention or alias")
            self._definitions.update(dict.fromkeys(keys, convention))

    def get(self, convention_id: str) -> DayCountConvention:
        with self._lock:
            try:
                return self._definitions[_key(convention_id)]
            except KeyError:
                raise ValueError(f"Unknown day-count convention {convention_id!r}") from None

    resolve = get

    def list_conventions(self) -> tuple[DayCountConvention, ...]:
        with self._lock:
            items = {item.convention_id: item for item in self._definitions.values()}
            return tuple(items[name] for name in sorted(items))


DEFAULT_REGISTRY = DayCountRegistry()
