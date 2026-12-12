"""Safe data configuration: no Python expressions, callable payloads or dynamic imports."""

import json
from dataclasses import fields
from datetime import date, datetime
from decimal import Decimal

from .exceptions import InvalidRollSpecification
from .types import (
    ContractSelectionSpec,
    ContractTieBreakPolicy,
    ObservationSettings,
    RollConstraint,
    RollStrategySpec,
    RollTriggerSpec,
    RollWindowSpec,
    WeightProfileSpec,
)


def _record(cls, mapping, aliases=None):
    if not isinstance(mapping, dict):
        raise InvalidRollSpecification("Roll configuration nodes must be mappings.")
    aliases = aliases or {}
    values = {aliases.get(key, key): value for key, value in mapping.items()}
    if len(values) != len(mapping) or set(values) - {
        f.name for f in fields(cls) if f.init
    }:
        raise InvalidRollSpecification("Duplicate or unknown configuration keys.")
    return values


def roll_strategy_from_mapping(mapping):
    values = _record(RollStrategySpec, dict(mapping))
    for name, cls, aliases in (
        ("trigger", RollTriggerSpec, {"type": "trigger_type"}),
        ("selector", ContractSelectionSpec, {"type": "selection_type"}),
        ("window", RollWindowSpec, {"type": "window_type"}),
        ("weight_profile", WeightProfileSpec, {"type": "profile_type"}),
        ("tie_break_policy", ContractTieBreakPolicy, {}),
        ("observation_settings", ObservationSettings, {}),
    ):
        if name in values:
            data = _record(cls, values[name], aliases)
            if name == "trigger":
                if "fixed_date" in data:
                    data["fixed_date"] = date.fromisoformat(data["fixed_date"])
                if "children" in data:
                    raise InvalidRollSpecification(
                        "Nested trigger graphs use the safe calendar serialisation schema."
                    )
            if name == "window":
                for key in ("start_date", "end_date"):
                    if key in data and data[key] is not None:
                        data[key] = date.fromisoformat(data[key])
            values[name] = cls(**data)
    constraints = []
    for raw in values.get("constraints", ()):
        raw = dict(raw)
        if "event" in raw:
            raw["event_type"] = raw.pop("event")
        if "buffer_business_days" in raw:
            raw["buffer"] = raw.pop("buffer_business_days")
            raw["buffer_basis"] = "business_days"
        if "constraint_id" not in raw:
            raw["constraint_id"] = f"constraint-{len(constraints) + 1}"
        constraints.append(RollConstraint(**_record(RollConstraint, raw)))
    values["constraints"] = tuple(constraints)
    for key in ("effective_from", "effective_to"):
        if key in values and values[key] is not None:
            values[key] = date.fromisoformat(values[key])
    for key in ("published_at", "recorded_at"):
        if key in values and values[key] is not None:
            values[key] = datetime.fromisoformat(values[key])
    return RollStrategySpec(**values)


def roll_strategy_from_json(payload, *, max_bytes=1000000):
    if not isinstance(payload, str) or len(payload.encode()) > max_bytes:
        raise InvalidRollSpecification("Roll configuration exceeds its input limit.")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise InvalidRollSpecification("Duplicate JSON configuration key.")
            result[key] = value
        return result

    def reject(value):
        raise InvalidRollSpecification("Nonfinite JSON numbers are forbidden.")

    try:
        mapping = json.loads(
            payload,
            parse_float=Decimal,
            parse_constant=reject,
            object_pairs_hook=unique,
        )
        if not isinstance(mapping, dict):
            raise InvalidRollSpecification("Expected a strategy mapping.")
        return roll_strategy_from_mapping(mapping)
    except (RecursionError, json.JSONDecodeError) as exc:
        raise InvalidRollSpecification(
            "Malformed or excessively nested strategy JSON."
        ) from exc
