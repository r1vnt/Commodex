"""Readable instrument roles keyed by Calendar event codes.

Calendar represents contractual termination as an external event.
"""

from enum import StrEnum

from ....core.calendar.lifecycle.enums import AmendmentPolicy, ContractEventType


class LifecycleEvent(StrEnum):
    LISTING = ContractEventType.FLD.value
    FIRST_TRADE = ContractEventType.FTD.value
    LAST_TRADE = ContractEventType.LTD.value
    EXPIRY = ContractEventType.EXP.value
    FIRST_NOTICE = ContractEventType.FND.value
    LAST_NOTICE = ContractEventType.LND.value
    FIRST_DELIVERY = ContractEventType.FDD.value
    LAST_DELIVERY = ContractEventType.LDD.value
    EXERCISE = ContractEventType.EXD.value
    EXERCISE_CUTOFF = ContractEventType.EX_CUTOFF.value
    ASSIGNMENT = ContractEventType.ASSIGN.value
    FIXING = ContractEventType.FIX.value
    PUBLICATION = ContractEventType.PUB.value
    FINAL_SETTLEMENT = ContractEventType.FSD.value
    PAYMENT = ContractEventType.PAY.value
    TERMINATION = ContractEventType.EXTERNAL.value
    DELISTING = ContractEventType.DELST.value
