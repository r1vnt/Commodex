"""Duration instructions declared by the venue."""

from enum import StrEnum


class TimeInForce(StrEnum):
    DAY = "day"
    GTC = "gtc"
    IOC = "ioc"
    FOK = "fok"
    GTD = "gtd"
    SESSION = "session"
