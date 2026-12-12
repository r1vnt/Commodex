"""Bounded data-only profile loading; source timestamps never default to today's clock."""

import json
from dataclasses import fields
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from ..prompts.enums import YearLabelPolicy
from ..tenors import SeasonDefinition
from .exceptions import InvalidPeriodProfileError
from .types import DeliveryProfile, OperationalYearDefinition, PricingPeriodProfile


def _bounded(value, *, max_nodes=10000, max_depth=32):
    active = set()
    count = 0

    def visit(item, depth):
        nonlocal count
        count += 1
        if count > max_nodes or depth > max_depth:
            raise InvalidPeriodProfileError(
                "Profile configuration exceeds its resource bounds."
            )
        if isinstance(item, (dict, list, tuple)):
            if id(item) in active:
                raise InvalidPeriodProfileError(
                    "Recursive profile configuration is forbidden."
                )
            active.add(id(item))
            for child in item.values() if isinstance(item, dict) else item:
                visit(child, depth + 1)
            active.remove(id(item))

    visit(value, 0)


def _fields(cls, data):
    if not isinstance(data, dict):
        raise InvalidPeriodProfileError("Profile sections must be mappings.")
    values = dict(data)
    if set(values) - {f.name for f in fields(cls) if f.init}:
        raise InvalidPeriodProfileError("Unknown profile configuration key.")
    for name in ("effective_from", "effective_to"):
        if isinstance(values.get(name), str):
            values[name] = date.fromisoformat(values[name])
    for name in ("published_at", "recorded_at"):
        if isinstance(values.get(name), str):
            values[name] = datetime.fromisoformat(values[name])
    return values


def period_profile_from_mapping(mapping, *, published_at=None, recorded_at=None):
    values = dict(mapping)
    _bounded(values)
    schema = values.pop("schema_version", "1.0")
    if schema != "1.0":
        raise InvalidPeriodProfileError("Unknown period profile schema version.")
    if "profile" in values:
        if set(values) != {"profile"}:
            raise InvalidPeriodProfileError("Unknown profile document envelope keys.")
        values = dict(values["profile"])
    if "season_definitions" in values:
        if "seasons" in values:
            raise InvalidPeriodProfileError("Duplicate seasonal definition forms.")
        seasons = []
        for name, raw in values.pop("season_definitions").items():
            raw = dict(raw)
            allowed = {
                "start_month",
                "start_day",
                "end_month",
                "end_day",
                "crosses_year_boundary",
                "year_label_policy",
                "end_exclusive",
            }
            if set(raw) - allowed:
                raise InvalidPeriodProfileError("Unknown seasonal definition key.")
            sm, sd, em, ed = (
                raw[key] for key in ("start_month", "start_day", "end_month", "end_day")
            )
            exclusive = raw.get("end_exclusive", True)
            if type(exclusive) is not bool:
                raise InvalidPeriodProfileError("end_exclusive must be Boolean.")
            if exclusive:
                previous = date(2000, em, ed) - timedelta(days=1)
                em, ed = previous.month, previous.day
            crosses = raw.get("crosses_year_boundary", (em, ed) < (sm, sd))
            policy = raw.get("year_label_policy", "start_year")
            if policy in ("dual_year", "full_dual_year"):
                policy = "span"
            seasons.append(
                SeasonDefinition(
                    f"{values['profile_id']}.{name}",
                    name,
                    sm,
                    sd,
                    em,
                    ed,
                    crosses,
                    YearLabelPolicy.from_wire(policy),
                )
            )
        values["seasons"] = tuple(seasons)
    years = list(values.get("operational_years", ()))
    for key, kind in (
        ("gas_year", "gas"),
        ("crop_year", "crop"),
        ("marketing_year", "marketing"),
        ("financial_year", "financial"),
        ("water_year", "water"),
        ("compliance_year", "compliance"),
        ("vintage_year", "vintage"),
    ):
        if key in values:
            raw = dict(values.pop(key))
            raw.setdefault("definition_id", f"{values['profile_id']}.{kind}")
            raw.setdefault("year_type", kind)
            raw.setdefault("timezone", values.get("timezone", "UTC"))
            raw.setdefault("start_time", values.get("day_boundary", time(0)))
            if isinstance(raw.get("start_time"), str):
                raw["start_time"] = time.fromisoformat(raw["start_time"])
            years.append(
                OperationalYearDefinition(**_fields(OperationalYearDefinition, raw))
            )
    if years:
        values["operational_years"] = tuple(
            y
            if isinstance(y, OperationalYearDefinition)
            else OperationalYearDefinition(**_fields(OperationalYearDefinition, y))
            for y in years
        )
    if "balance_of_month" in values:
        raw = values.pop("balance_of_month")
        if (
            set(raw) != {"include_current_delivery_day"}
            or type(raw["include_current_delivery_day"]) is not bool
        ):
            raise InvalidPeriodProfileError("Unknown balance-of-month policy.")
        policies = dict(values.get("balance_policies", ()))
        policies["month"] = (
            "include_current"
            if raw["include_current_delivery_day"]
            else "exclude_current"
        )
        values["balance_policies"] = tuple(policies.items())
    if "delivery_profile" in values and isinstance(values["delivery_profile"], dict):
        raw = dict(values["delivery_profile"])
        raw.setdefault("profile_id", values["profile_id"] + ".delivery")
        if "time_windows" in raw:
            raw["time_windows"] = tuple(
                tuple(time.fromisoformat(v) if isinstance(v, str) else v for v in pair)
                for pair in raw["time_windows"]
            )
        if "resolution_seconds" in raw:
            if "resolution" in raw:
                raise InvalidPeriodProfileError("Duplicate delivery resolutions.")
            seconds = raw.pop("resolution_seconds")
            if type(seconds) is not int:
                raise InvalidPeriodProfileError("Resolution seconds must be integral.")
            raw["resolution"] = timedelta(seconds=seconds)
        values["delivery_profile"] = DeliveryProfile(**_fields(DeliveryProfile, raw))
    for name in ("day_boundary", "balance_cutoff"):
        if isinstance(values.get(name), str):
            values[name] = time.fromisoformat(values[name])
    if isinstance(values.get("aliases"), dict):
        values["aliases"] = tuple(values["aliases"].items())
    if (
        "boundary_policy" in values
        and values.pop("boundary_policy") != "left_closed_right_open"
    ):
        raise InvalidPeriodProfileError(
            "Only explicit half-open profile bounds are supported."
        )
    if "weighting_method" in values:
        values["default_weighting_method"] = values.pop("weighting_method")
    if published_at is not None:
        values["published_at"] = published_at
    if recorded_at is not None:
        values["recorded_at"] = recorded_at
    return PricingPeriodProfile(**_fields(PricingPeriodProfile, values))


def load_period_profile(source, *, format="json", max_bytes=1000000, **metadata):
    if not isinstance(source, str) or len(source.encode("utf-8")) > max_bytes:
        raise InvalidPeriodProfileError("Profile input exceeds its size bound.")
    try:
        if format == "json":

            def unique(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise InvalidPeriodProfileError("Duplicate JSON profile key.")
                    result[key] = value
                return result

            def reject(value):
                raise InvalidPeriodProfileError(
                    "Nonfinite JSON profile values are forbidden."
                )

            payload = json.loads(
                source,
                parse_float=Decimal,
                parse_constant=reject,
                object_pairs_hook=unique,
            )
        elif format == "toml":
            import tomllib

            try:
                payload = tomllib.loads(source)
            except tomllib.TOMLDecodeError as exc:
                raise InvalidPeriodProfileError(
                    "Malformed TOML period profile.", cause=exc
                ) from exc
        elif format == "yaml":
            try:
                import yaml
            except ImportError as exc:
                raise InvalidPeriodProfileError(
                    "YAML profile loading requires the optional PyYAML dependency."
                ) from exc
            try:
                payload = yaml.safe_load(source)
            except yaml.YAMLError as exc:
                raise InvalidPeriodProfileError(
                    "Malformed or unsafe YAML period profile.", cause=exc
                ) from exc
        else:
            raise InvalidPeriodProfileError("Profile format must be json/toml/yaml.")
        return period_profile_from_mapping(payload, **metadata)
    except (RecursionError, json.JSONDecodeError) as exc:
        raise InvalidPeriodProfileError(
            "Malformed or excessively nested profile input.", cause=exc
        ) from exc


def load_packaged_period_profile(name, **metadata):
    """Load an explicitly synthetic example, without inventing publication dates."""
    from importlib.resources import files

    from ..exchanges.validation import validate_reference_data

    paths = {
        "standard_calendar": "pricing_periods/standard_calendar.json",
        "european_gas_synthetic": "pricing_periods/european_gas_synthetic.json",
        "synthetic_peakload": "delivery_profiles/synthetic_peakload.json",
    }
    if name not in paths:
        raise InvalidPeriodProfileError("Unknown packaged synthetic period profile.")
    validate_reference_data()
    source = (
        files("commodex.core.calendar")
        .joinpath("reference_data", *paths[name].split("/"))
        .read_text(encoding="utf-8")
    )
    return load_period_profile(source, **metadata)
