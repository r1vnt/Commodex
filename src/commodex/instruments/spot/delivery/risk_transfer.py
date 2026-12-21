"""Risk can pass independently of title and physical possession."""

from ....core.conventions.delivery import RiskTransferConvention, RiskTransferTrigger
from ...lifecycle.delivery import record_risk_transfer

__all__ = ["RiskTransferConvention", "RiskTransferTrigger", "record_risk_transfer"]
