"""Evaluate the full pipeline on an isolated branch of the immutable journal."""


def simulate_event(engine, event, *, as_of=None, facts=None):
    return engine._fork().process_event(event, as_of=as_of, facts=facts)


def simulate_lifecycle(engine, events=None, *, as_of=None, facts=None):
    branch = engine._fork()
    if events is None:
        return branch.advance_to(as_of, facts=facts)
    return branch.process_events(events, as_of=as_of, facts=facts)
