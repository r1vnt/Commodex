"""Retain the original order and independent versions of forward definitions."""

from ..base import ForwardStrip


def strip(strip_id, forwards):
    return ForwardStrip(strip_id=strip_id, forwards=tuple(forwards))
