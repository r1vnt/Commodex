"""External contractual evidence controls activation."""

from dataclasses import replace

from ...specifications.identifiers import _text


def conditional(contract, *, condition_id):
    return replace(contract, condition_id=_text(condition_id, "condition_id"))
