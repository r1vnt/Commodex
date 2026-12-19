"""Deterministic SHA-256 fingerprinting for declarative payoff expressions (Section 6.5)."""

from __future__ import annotations

import hashlib

from .base import ExpressionNode
from .serialisation import serialise_expression_json

__all__ = ("fingerprint_expression",)


def fingerprint_expression(expr: ExpressionNode) -> str:
    """Compute a deterministic SHA-256 hex digest over the canonical JSON encoding of ``expr``."""
    canonical = serialise_expression_json(expr)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
