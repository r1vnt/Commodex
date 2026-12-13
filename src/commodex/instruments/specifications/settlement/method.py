"""Keep Core's detailed net/gross methods and the instrument-only position outcome."""

from .enums import SettlementMethod, SettlementType

CASH_METHODS = frozenset((SettlementMethod.CASH, SettlementMethod.NET_CASH,
                          SettlementMethod.GROSS_CASH))
PHYSICAL_METHODS = frozenset((SettlementMethod.PHYSICAL, SettlementMethod.NET_PHYSICAL,
                              SettlementMethod.GROSS_PHYSICAL, SettlementMethod.IN_KIND))


def normalise_method(value: SettlementMethod | SettlementType | str) -> SettlementMethod | SettlementType:
    if value == SettlementType.POSITION_CREATION:
        return SettlementType.POSITION_CREATION
    return SettlementMethod(value)
