"""Contract-specific prerequisites. Settlement here denotes final discharge."""

from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter

from .exceptions import SpotValidationError


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotDependencies:
    pricing: tuple[str, ...] = ()
    delivery: tuple[str, ...] = ()
    settlement: tuple[str, ...] = ("pricing", "delivery")

    def __post_init__(self):
        for stage in ("pricing", "delivery", "settlement"):
            items = getattr(self, stage)
            if isinstance(items, str):
                raise SpotValidationError("Expected a sequence of dependency names")
            items = tuple(items)
            if any(not isinstance(item, str) or not item.strip() for item in items):
                raise SpotValidationError("Invalid spot dependency")
            object.__setattr__(self, stage, tuple(dict.fromkeys(items)))
        self.order()

    def order(self) -> tuple[str, ...]:
        """External names are leaf inputs. Stage references must form an acyclic graph."""
        try:
            return tuple(TopologicalSorter({
                "pricing": self.pricing, "delivery": self.delivery, "settlement": self.settlement,
            }).static_order())
        except CycleError as exc:
            raise SpotValidationError("Circular spot dependencies") from exc
