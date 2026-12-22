"""Authorise ordered substitutes on an individual dated fixing."""

from dataclasses import replace

from ..exceptions import ForwardValidationError


def with_substitutes(fixing, *references):
    if not references or fixing.reference in references or len(set(references)) != len(references):
        raise ForwardValidationError("Supply distinct alternative references")
    return replace(fixing, substitutes=references)
