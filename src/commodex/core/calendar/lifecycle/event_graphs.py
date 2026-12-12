"""Deterministic dependency evaluation across contracts and external facts."""

from dataclasses import replace
from datetime import date
from types import MappingProxyType

from ..date_rules import FixedDateRule, RuleContext, evaluate_rule
from ..expiry.rule_registry import registry_snapshot, visible
from ..tenors import tenor_to_date_range
from .cutoff_times import resolve_cutoff
from .enums import *
from .types import (
    ContractEvent,
    ContractLifecycle,
    ContractReference,
    EventReference,
    LifecycleContext,
    LifecycleError,
    LifecycleWindow,
    MissingLifecycleInput,
    instant,
)


def _verified_sources(provenance, as_of):
    from ..types import CalendarProvenance

    return any(
        isinstance(source, CalendarProvenance)
        and source.verification_status.value
        in ("independently_verified", "official_reference_verified")
        and source.source_url
        and source.content_hash
        and source.published_at is not None
        and (as_of is None or source.published_at <= as_of)
        for source in provenance
    )


class LifecycleGraph:
    """A graph pins one registry snapshot and never caches across historical queries."""

    def __init__(
        self,
        contract,
        *,
        registry=None,
        as_of=None,
        recorded_as_of=None,
        context=None,
        strict=True,
        definition_version=None,
        max_nodes=10000,
        max_depth=64,
    ):
        self.registry = registry_snapshot(registry)
        self.contract = (
            self.registry.get_contract(contract)
            if isinstance(contract, str)
            else contract
        )
        if not isinstance(self.contract, ContractReference):
            raise TypeError("Expected ContractReference.")
        registered = next(
            (
                c
                for c in self.registry.contracts
                if c.contract_id == self.contract.contract_id
            ),
            None,
        )
        if registered is not None and registered != self.contract:
            raise LifecycleError("Contract identity conflicts with the registry.")
        if type(strict) is not bool:
            raise TypeError("strict must be bool.")
        self.strict = strict
        self.as_of = None if as_of is None else instant(as_of)
        self.recorded_as_of = (
            self.as_of if recorded_as_of is None else instant(recorded_as_of)
        )
        if self.as_of is None and self.recorded_as_of is not None:
            raise LifecycleError("recorded_as_of requires as_of.")
        if strict and self.as_of is None:
            raise MissingLifecycleInput("Strict lifecycle calculations require as_of.")
        self.context = LifecycleContext() if context is None else context
        if not isinstance(self.context, LifecycleContext):
            raise TypeError("Expected LifecycleContext.")
        if type(max_nodes) is not int or not 1 <= max_nodes <= 100000:
            raise LifecycleError("Invalid graph node limit.")
        if type(max_depth) is not int or not 1 <= max_depth <= 128:
            raise LifecycleError("Invalid graph depth limit.")
        self.max_nodes, self.max_depth = max_nodes, max_depth
        self.definition_version = definition_version
        self.results, self.edges, self.active, self.applied = {}, {}, [], []

    def definition(self, contract):
        version = (
            self.definition_version
            if contract.contract_id == self.contract.contract_id
            else None
        )
        return self.registry.get_definition(
            contract.product_id,
            version,
            on_date=tenor_to_date_range(contract.tenor).start,
            as_of=self.as_of,
            recorded_as_of=self.recorded_as_of,
        )

    def target(self, source, reference):
        if reference.relationship == EventRelationship.EXTERNAL:
            return None
        if reference.contract_id is not None:
            target = (
                self.contract
                if reference.contract_id == self.contract.contract_id
                else self.registry.get_contract(reference.contract_id)
            )
        elif reference.relationship == EventRelationship.UNDERLYING:
            if len(source.underlying_contract_ids) != 1:
                raise MissingLifecycleInput("Select an explicit underlying contract.")
            target = self.registry.get_contract(source.underlying_contract_ids[0])
        elif reference.relationship in (
            EventRelationship.PREVIOUS_CONTRACT,
            EventRelationship.SUBSEQUENT_CONTRACT,
        ):
            key = f"{source.contract_id}:{reference.relationship.value}"
            if key not in self.context.anchors:
                raise MissingLifecycleInput(
                    f"Missing explicitly listed contract link {key}."
                )
            target = self.registry.get_contract(self.context.anchors[key])
        else:
            target = source
        return target

    def key(self, source, reference):
        target = self.target(source, reference)
        return (
            ("external", reference.external_key, reference.occurrence_index)
            if target is None
            else (target.contract_id, reference.event_type, reference.occurrence_index)
        )

    def external(self, reference):
        records = [
            r
            for r in self.context.external_events
            if r.key == reference.external_key
            and visible(r, self.as_of, self.recorded_as_of)
        ]
        if not records:
            raise MissingLifecycleInput(
                f"External event {reference.external_key!r} is unknown at the cutoff."
            )
        records.sort(key=lambda r: (r.published_at, r.recorded_at))
        if len(records) > 1 and (records[-1].published_at, records[-1].recorded_at) == (
            records[-2].published_at,
            records[-2].recorded_at,
        ):
            raise LifecycleError("Ambiguous external event revision.")
        record = records[-1]
        if record.status in (
            EventResolutionStatus.CANCELLED,
            EventResolutionStatus.WITHDRAWN,
            EventResolutionStatus.UNAVAILABLE,
            EventResolutionStatus.UNRESOLVED,
        ):
            raise MissingLifecycleInput("External event is not available.")
        if self.strict and record.status in (
            EventResolutionStatus.PROJECTED,
            EventResolutionStatus.PROVISIONAL,
        ):
            raise MissingLifecycleInput(
                "Strict mode rejects unconfirmed external inputs."
            )
        if self.strict and not _verified_sources(record.provenance, self.as_of):
            raise MissingLifecycleInput(
                "External event lacks verified source provenance."
            )
        return ContractEvent(
            "external",
            reference.event_type,
            reference.occurrence_index,
            record.value,
            EventApplicability.REQUIRED,
            record.status,
            record.key,
            "external",
            provenance=record.provenance,
        )

    def select_rule(self, contract, reference):
        definition = self.definition(contract)
        ids = {
            r.rule_id
            for r in self.registry.rules
            if r.rule_id in definition.rule_ids
            and r.event_type == reference.event_type
            and r.occurrence_index == reference.occurrence_index
        }
        if len(ids) != 1:
            raise MissingLifecycleInput(
                f"No unique rule for {contract.contract_id}:{reference.event_type}:{reference.occurrence_index}."
            )
        period = tenor_to_date_range(contract.tenor)
        rule = self.registry.get_rule(
            next(iter(ids)),
            on_date=period.start,
            as_of=self.as_of,
            recorded_as_of=self.recorded_as_of,
        )
        if rule.product_id != contract.product_id:
            raise LifecycleError("Rule belongs to a different product.")
        if rule.tenor_types and type(contract.tenor).__name__ not in rule.tenor_types:
            raise LifecycleError("Rule is not applicable to this tenor type.")
        if self.strict and (
            rule.is_projected
            or rule.verification_status
            not in ("independently_verified", "official_reference_verified")
            or not _verified_sources(rule.provenance, self.as_of)
        ):
            raise MissingLifecycleInput(
                f"Rule {rule.rule_id} lacks independently verified reference coverage."
            )
        return rule

    def resolve(self, source, reference):
        key = self.key(source, reference)
        if self.active:
            self.edges.setdefault(self.active[-1], set()).add(key)
        if key in self.active:
            raise LifecycleError(
                "Circular lifecycle dependency: "
                + " -> ".join(map(str, (*self.active, key)))
            )
        if key in self.results:
            return self.results[key]
        if (
            len(self.results) + len(self.active) >= self.max_nodes
            or len(self.active) >= self.max_depth
        ):
            raise LifecycleError("Lifecycle graph resource limit exceeded.")
        target = self.target(source, reference)
        self.active.append(key)
        try:
            if target is None:
                event = self.external(reference)
            else:
                rule = None
                try:
                    rule = self.select_rule(target, reference)
                    event = self.calculate(target, rule)
                except MissingLifecycleInput as exc:
                    if self.strict:
                        raise
                    if rule is None:
                        candidates = [
                            r
                            for r in self.registry.rules
                            if r.rule_id in self.definition(target).rule_ids
                            and r.event_type == reference.event_type
                            and r.occurrence_index == reference.occurrence_index
                        ]
                        if not candidates:
                            raise
                        # No unavailable version's date, provenance or formula leaks into a partial result.
                        event = ContractEvent(
                            target.contract_id,
                            reference.event_type,
                            reference.occurrence_index,
                            None,
                            EventApplicability.UNKNOWN,
                            EventResolutionStatus.UNRESOLVED,
                            candidates[0].rule_id,
                            "unavailable",
                            warnings=(str(exc),),
                        )
                        self.results[key] = event
                        return event
                    event = ContractEvent(
                        target.contract_id,
                        rule.event_type,
                        rule.occurrence_index,
                        None,
                        rule.applicability,
                        EventResolutionStatus.UNRESOLVED,
                        rule.rule_id,
                        rule.version,
                        provenance=rule.provenance,
                        warnings=(str(exc),),
                    )
            self.results[key] = event
            return event
        finally:
            self.active.pop()

    def dependency(self, contract, reference):
        event = self.resolve(contract, reference)
        if event.value is None:
            raise MissingLifecycleInput(
                f"Unresolved dependency {reference.event_type}."
            )
        return event

    def anchor(self, contract, anchor):
        kind = anchor.anchor_type
        period = tenor_to_date_range(contract.tenor)
        if kind == AnchorType.CONTRACT_MONTH_START:
            return period.start
        if kind == AnchorType.CONTRACT_MONTH_END:
            from datetime import timedelta

            return period.end - timedelta(days=1)
        if kind == AnchorType.CONTRACT_YEAR_START:
            return date(period.start.year, 1, 1)
        if kind in (AnchorType.EXPLICIT_DATE, AnchorType.TRADE_TIMESTAMP):
            return anchor.value
        if kind == AnchorType.PROMPT_DATE:
            from ..tenors import PromptDateTenor

            if not isinstance(contract.tenor, PromptDateTenor):
                raise MissingLifecycleInput("Exact prompt date tenor required.")
            return contract.tenor.prompt_date
        if kind in (AnchorType.CONTRACT_EVENT, AnchorType.UNDERLYING_EVENT):
            ref = anchor.event
            if (
                kind == AnchorType.UNDERLYING_EVENT
                and ref.relationship == EventRelationship.SAME_CONTRACT
            ):
                ref = replace(ref, relationship=EventRelationship.UNDERLYING)
            return self.dependency(contract, ref).value
        if kind in (AnchorType.EXTERNAL_EVENT, AnchorType.AUCTION_EVENT):
            return self.dependency(
                contract,
                EventReference(
                    ContractEventType.EXTERNAL,
                    relationship=EventRelationship.EXTERNAL,
                    external_key=anchor.key,
                ),
            ).value
        key = f"{contract.contract_id}:{anchor.key or kind.value}"
        record = self.context.anchors.get(key)
        # Non-tenor anchors are information-bearing records, not unversioned dates.
        from .types import ExternalEventRecord

        if not isinstance(record, ExternalEventRecord) or not visible(
            record, self.as_of, self.recorded_as_of
        ):
            raise MissingLifecycleInput(f"Missing visible anchor {key}.")
        if self.strict and (
            not record.provenance or record.status != EventResolutionStatus.CONFIRMED
        ):
            raise MissingLifecycleInput("Anchor lacks confirmed provenance.")
        return record.value

    def listed(self, contract, rule):
        snapshots = [
            s
            for s in self.registry.listings
            if s.contract_id == contract.contract_id
            and (
                contract.listing_version is None
                or s.listing_version == contract.listing_version
            )
            and (
                self.as_of is None
                or s.established_at <= min(self.as_of, self.recorded_as_of)
            )
        ]
        if len(snapshots) != 1:
            raise MissingLifecycleInput(
                "Select an available, unambiguous listing snapshot."
            )
        event = next(
            (
                e
                for e in snapshots[0].events
                if (e.event_type, e.occurrence_index)
                == (rule.event_type, rule.occurrence_index)
            ),
            None,
        )
        if event is None:
            raise MissingLifecycleInput("Listed event value is unavailable.")
        if self.strict and not _verified_sources(event.provenance, self.as_of):
            raise MissingLifecycleInput(
                "Listing snapshot lacks independently verified provenance."
            )
        return event

    def override(self, contract, rule):
        records = [
            o
            for o in self.registry.overrides
            if (o.contract_id, o.event_type, o.occurrence_index)
            == (contract.contract_id, rule.event_type, rule.occurrence_index)
            and visible(o, self.as_of, self.recorded_as_of)
            and (self.as_of is None or o.effective_at <= self.as_of)
        ]
        superseded = {key for o in records for key in o.supersedes}
        records = [o for o in records if o.override_id not in superseded]
        if len(records) > 1:
            raise LifecycleError("Unresolved contractual override conflict.")
        return records[0] if records else None

    def calculate(self, contract, rule):
        if rule.applicability in (
            EventApplicability.UNKNOWN,
            EventApplicability.CONDITIONAL,
        ):
            resolved = self.context.applicability.get(
                f"{contract.contract_id}:{rule.rule_id}"
            )
            if resolved not in (
                EventApplicability.REQUIRED,
                EventApplicability.OPTIONAL,
                EventApplicability.NOT_APPLICABLE,
            ):
                raise MissingLifecycleInput(
                    "Applicability must be resolved explicitly for this contract."
                )
            rule = replace(rule, applicability=resolved)
        if rule.applicability == EventApplicability.NOT_APPLICABLE:
            return ContractEvent(
                contract.contract_id,
                rule.event_type,
                rule.occurrence_index,
                None,
                rule.applicability,
                EventResolutionStatus.UNAVAILABLE,
                rule.rule_id,
                rule.version,
            )
        policy = rule.amendment_policy
        override = self.override(contract, rule)
        frozen = None
        if (
            policy != AmendmentPolicy.RECALCULATE
            and policy != AmendmentPolicy.EXPLICIT_OVERRIDE_ONLY
        ):
            frozen = self.listed(contract, rule)
        if policy == AmendmentPolicy.FREEZE_AT_LISTING:
            return frozen
        if policy == AmendmentPolicy.FREEZE_UNLESS_OFFICIAL_OVERRIDE and (
            override is None or not override.official
        ):
            return frozen
        if policy == AmendmentPolicy.FREEZE_UNLESS_INVALID:
            predicate = self.context.listed_event_is_valid
            if not callable(predicate):
                raise MissingLifecycleInput(
                    "FREEZE_UNLESS_INVALID requires an explicit validity predicate."
                )
            valid = predicate(contract, frozen, self.context, self.as_of)
            if type(valid) is not bool:
                raise LifecycleError(
                    "Listed-event validity predicate must return bool."
                )
            if valid and override is None:
                return frozen
        if policy == AmendmentPolicy.CONTRACT_SPECIFIC:
            selector = self.context.amendment_selector
            if not callable(selector):
                raise MissingLifecycleInput(
                    "Contract-specific amendment policy is not registered."
                )
            decision = selector(contract, rule, frozen, override, self.as_of)
            if decision == "freeze":
                return frozen
            if decision not in ("recalculate", "override"):
                raise LifecycleError("Invalid contract-specific amendment decision.")
            if decision == "override" and override is None:
                raise MissingLifecycleInput("Required contract amendment is absent.")
            if decision == "recalculate":
                override = None
        if override is not None:
            if override.original_value is not None:
                original = frozen
                previous = [
                    o
                    for o in self.registry.overrides
                    if o.override_id in override.supersedes
                    and visible(o, self.as_of, self.recorded_as_of)
                ]
                previous_values = {o.replacement_value for o in previous}
                if len(previous_values) > 1:
                    raise LifecycleError(
                        "Superseded amendments disagree on the original event value."
                    )
                if previous_values:
                    original = replace(
                        self.calculate_base(contract, rule),
                        value=next(iter(previous_values)),
                    )
                elif original is None:
                    original = self.calculate_base(contract, rule)
                if original.value != override.original_value:
                    raise LifecycleError("Override original value does not match.")
            if self.strict and (not override.official or not override.provenance):
                raise MissingLifecycleInput(
                    "Strict mode requires an official sourced override."
                )
            self.applied.append(override.override_id)
            return ContractEvent(
                contract.contract_id,
                rule.event_type,
                rule.occurrence_index,
                override.replacement_value,
                rule.applicability,
                EventResolutionStatus.OVERRIDDEN,
                rule.rule_id,
                rule.version,
                trace=(
                    (
                        "override",
                        override.override_id,
                        override.reason,
                        override.original_value,
                    ),
                ),
                provenance=rule.provenance + override.provenance,
                timezone=rule.cutoff.timezone,
            )
        if policy == AmendmentPolicy.EXPLICIT_OVERRIDE_ONLY:
            raise MissingLifecycleInput("Explicit override required.")
        return self.calculate_base(contract, rule)

    def calculate_base(self, contract, rule):
        for ref in rule.dependencies:
            self.dependency(contract, ref)
        named = {
            name: self.dependency(contract, ref).value
            for name, ref in rule.named_dependencies
        }
        value = self.anchor(contract, rule.anchor)
        trace, versions = (("anchor", rule.anchor.anchor_type.value, value),), ()
        if rule.calculation is not None:
            ctx = self.context.rule_context or RuleContext()
            if not isinstance(ctx, RuleContext):
                raise TypeError("Expected core RuleContext.")
            if ctx.as_of is not None and ctx.as_of != self.as_of:
                raise LifecycleError("Date-rule context information cutoff conflicts.")
            calendar = (
                self.context.calendars.get(rule.calendar_id)
                if rule.calendar_id
                else ctx.calendar
            )
            if rule.calendar_id and calendar is None:
                raise MissingLifecycleInput(
                    f"Missing explicit calendar {rule.calendar_id}."
                )
            if isinstance(calendar, str):
                raise MissingLifecycleInput(
                    "Supply an explicitly bound versioned calendar, rather than a current calendar ID."
                )
            if getattr(calendar, "as_of", self.as_of) != self.as_of:
                raise LifecycleError(
                    "Calendar information cutoff conflicts with the lifecycle query."
                )
            definitions = dict(ctx.events)
            for name, dependency in named.items():
                if type(dependency) is not date:
                    raise LifecycleError(
                        "Named date-rule dependencies must be dates; timestamp offsets belong in cutoff rules."
                    )
                if name in definitions:
                    raise LifecycleError(
                        "Named lifecycle dependency conflicts with the date-rule context."
                    )
                definitions[name] = FixedDateRule(dependency)
            ctx = replace(ctx, calendar=calendar, as_of=self.as_of, events=definitions)
            result = evaluate_rule(
                rule.calculation, value, context=ctx, return_result=True
            )
            value, trace = result.value, trace + result.trace
            if calendar is not None:
                version = getattr(
                    calendar, "version", getattr(calendar, "calendar_version", None)
                )
                # A historical binding may span versions; preserve its audit report where available.
                if version is not None:
                    versions = (
                        (
                            rule.calendar_id
                            or getattr(calendar, "calendar_id", "context"),
                            str(version),
                        ),
                    )
                if callable(getattr(calendar, "report", None)):
                    report = calendar.report(value)
                    versions = tuple(
                        (str(cid), str(ver))
                        for cid, ver in report.calendar_versions
                        if cid is not None and ver is not None
                    )
                if self.strict and not versions:
                    raise MissingLifecycleInput(
                        "Calendar version provenance is unavailable."
                    )
        event_date = value if type(value) is date else None
        value = resolve_cutoff(
            rule.cutoff,
            value,
            resolve_event=lambda ref: self.dependency(contract, ref),
            context=self.context,
            as_of=self.as_of,
            recorded_as_of=self.recorded_as_of,
            strict=self.strict,
        )
        if rule.cutoff.cutoff_type in (
            CutoffType.EXPLICIT_TIMESTAMP,
            CutoffType.RELATIVE_TIMESTAMP,
            CutoffType.UNDERLYING_EVENT,
        ):
            event_date = None
        trace += (
            (
                "cutoff",
                rule.cutoff.cutoff_type.value,
                value,
                rule.cutoff.timezone,
                rule.cutoff.offset,
                rule.cutoff.ambiguous,
                rule.cutoff.nonexistent,
            ),
        )
        dependencies = [
            self.results[k]
            for k in self.edges.get(self.active[-1], ())
            if k in self.results
        ]
        projected = rule.is_projected or any(
            e.status
            in (EventResolutionStatus.PROJECTED, EventResolutionStatus.PROVISIONAL)
            for e in dependencies
        )
        status = (
            EventResolutionStatus.PROJECTED
            if projected
            else EventResolutionStatus.CALCULATED
        )
        versions = tuple(
            sorted(
                set(
                    versions
                    + tuple(pair for e in dependencies for pair in e.calendar_versions)
                )
            )
        )
        provenance = rule.provenance + tuple(
            p for e in dependencies for p in e.provenance
        )
        cutoff_record = self.context.cutoff_values.get(rule.cutoff.source_key)
        if cutoff_record is not None:
            provenance += cutoff_record.provenance
            if cutoff_record.status in (
                EventResolutionStatus.PROJECTED,
                EventResolutionStatus.PROVISIONAL,
            ):
                status = EventResolutionStatus.PROJECTED
        timezone_version = None
        if rule.cutoff.timezone is not None:
            from ..timezones import timezone_snapshot

            zone = timezone_snapshot(rule.cutoff.timezone)
            timezone_version = f"{zone.iana_version}:{zone.ruleset_sha256}"
        return ContractEvent(
            contract.contract_id,
            rule.event_type,
            rule.occurrence_index,
            value,
            rule.applicability,
            status,
            rule.rule_id,
            rule.version,
            versions,
            tuple(trace),
            provenance,
            ("Unverified contractual method.",)
            if rule.verification_status == "unverified"
            else (),
            "UTC"
            if rule.cutoff.cutoff_type == CutoffType.FIXED_UTC_TIME
            else rule.cutoff.timezone,
            timezone_version,
            event_date,
        )

    def evaluate(self):
        definition = self.definition(self.contract)
        # Discover event keys from code-owned registry records, never from assumed commodity families.
        keys = sorted(
            {
                (r.event_type, r.occurrence_index)
                for r in self.registry.rules
                if r.rule_id in definition.rule_ids
            },
            key=lambda p: (p[0].value, p[1]),
        )
        events = tuple(
            self.resolve(self.contract, EventReference(kind, occurrence_index=index))
            for kind, index in keys
        )
        windows, warnings = [], []
        for window in definition.windows:
            try:
                start = self.dependency(self.contract, window.start).value
                end = self.dependency(self.contract, window.end).value
                windows.append(
                    LifecycleWindow(
                        window.window_type,
                        start,
                        end,
                        window.include_start,
                        window.include_end,
                        window.position_side,
                    )
                )
            except MissingLifecycleInput as exc:
                if self.strict:
                    raise
                warnings.append(str(exc))
        import operator

        comparisons = {
            "<": operator.lt,
            "<=": operator.le,
            "==": operator.eq,
            ">=": operator.ge,
            ">": operator.gt,
        }
        for constraint in definition.constraints:
            try:
                left, right = (
                    self.dependency(self.contract, ref).value
                    for ref in (constraint.left, constraint.right)
                )
                if type(left) is not type(right):
                    raise LifecycleError(
                        "Event constraint compares incompatible precision."
                    )
                if not comparisons[constraint.operator](left, right):
                    raise LifecycleError("Configured lifecycle constraint failed.")
            except MissingLifecycleInput as exc:
                if self.strict:
                    raise
                warnings.append(str(exc))
        applicable = [
            e for e in events if e.applicability != EventApplicability.NOT_APPLICABLE
        ]
        resolved = sum(e.value is not None for e in applicable)
        complete = resolved == len(applicable) and not warnings
        completeness = (
            LifecycleCompleteness.COMPLETE
            if complete
            else (
                LifecycleCompleteness.PARTIAL
                if resolved
                else LifecycleCompleteness.UNRESOLVED
            )
        )
        verification = "independently_verified" if self.strict else "unverified"
        applied = tuple(
            dict.fromkeys(
                step[1]
                for e in events
                for step in e.trace
                if isinstance(step, tuple) and len(step) >= 2 and step[0] == "override"
            )
        )
        return ContractLifecycle(
            self.contract,
            definition.version,
            events,
            tuple(windows),
            definition.settlement_method,
            self.as_of,
            self.recorded_as_of,
            self.registry.registry_hash(),
            completeness,
            applied,
            tuple(warnings),
            verification_status=verification,
            definition=definition,
            override_records=tuple(
                o for o in self.registry.overrides if o.override_id in applied
            ),
        )


def build_lifecycle_graph(contract, **kwargs):
    return LifecycleGraph(contract, **kwargs)


def evaluate_lifecycle_graph(graph):
    return graph.evaluate()


def evaluate_contract_event(graph, reference):
    return graph.resolve(graph.contract, reference)


def trace_lifecycle_evaluation(graph):
    return tuple((key, event.trace) for key, event in graph.results.items())


def get_event_dependencies(graph, key):
    return tuple(sorted(graph.edges.get(key, ()), key=str))


def get_event_dependants(graph, key):
    return tuple(
        sorted((k for k, values in graph.edges.items() if key in values), key=str)
    )


def invalidate_dependent_events(graph, keys):
    affected = set(keys)
    pending = list(affected)
    while pending:
        for key in get_event_dependants(graph, pending.pop()):
            if key not in affected:
                affected.add(key)
                pending.append(key)
    for key in affected:
        graph.results.pop(key, None)
        graph.edges.pop(key, None)
    return tuple(sorted(affected, key=str))


def recalculate_affected_events(graph, keys, *, context=None):
    if context is not None:
        if not isinstance(context, LifecycleContext):
            raise TypeError("Expected LifecycleContext.")
        graph.context = context
    invalidate_dependent_events(graph, keys)
    graph.applied.clear()
    return graph.evaluate()


def topological_sort_events(graph):
    visited, active, order = set(), set(), []

    def visit(key):
        if key in active:
            raise LifecycleError("Circular lifecycle dependency.")
        if key in visited:
            return
        active.add(key)
        for dependency in get_event_dependencies(graph, key):
            visit(dependency)
        active.remove(key)
        visited.add(key)
        order.append(key)

    for key in sorted(graph.edges.keys() | graph.results.keys(), key=str):
        visit(key)
    return tuple(order)


def validate_lifecycle_graph(graph):
    graph.evaluate()
    topological_sort_events(graph)
    return True


def detect_circular_dependencies(graph):
    # Invalid graphs raise with the cycle path; a valid graph reports no cycle.
    validate_lifecycle_graph(graph)
    return ()


def resolve_event_dependencies(graph):
    graph.evaluate()
    return MappingProxyType(
        {key: get_event_dependencies(graph, key) for key in graph.results}
    )


def resolve_external_dependencies(graph):
    graph.evaluate()
    return tuple(e for key, e in graph.results.items() if key[0] == "external")


def explain_event_dependency(graph, key):
    return {
        "event": key,
        "dependencies": get_event_dependencies(graph, key),
        "dependants": get_event_dependants(graph, key),
    }
