"""Methodology support is distinct from independent official index verification."""


def get_roll_coverage(schedule):
    methodology = (
        None if schedule.strategy_spec is None else schedule.strategy_spec.methodology
    )
    from ..lifecycle.event_graphs import _verified_sources

    return {
        "strategy_id": schedule.strategy_id,
        "strategy_version": schedule.strategy_version,
        "status": schedule.status,
        "transfer_steps": len(schedule.steps),
        "calendar_versions": schedule.calendar_versions,
        "lifecycle_versions": schedule.lifecycle_versions,
        "warnings": schedule.warnings,
        "index_methodology": None
        if methodology is None
        else (methodology.methodology_id, methodology.provider_id, methodology.version),
        "methodology_verification_status": None
        if methodology is None
        else methodology.verification_status,
        "official_index_methodology_verified": bool(
            methodology is not None
            and methodology.verification_status == "official_reference_verified"
            and _verified_sources(methodology.provenance, schedule.as_of)
        ),
        "transition_kind": schedule.transition_kind,
        "execution_confirmed": False,
    }
