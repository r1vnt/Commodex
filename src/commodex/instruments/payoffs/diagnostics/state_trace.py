from ..fingerprinting import fingerprint_state


def state_trace(result):
    return tuple(fingerprint_state(s) if s is not None else None
                 for s in (result.state_before, result.state_after))
