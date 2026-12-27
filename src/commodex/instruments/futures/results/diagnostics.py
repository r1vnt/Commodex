"""Diagnostics raised while resolving a future.

A diagnostic names the resolution step that raised it, so a consumer can
tell an incomplete settlement chain from an unvalued margin balance. The
types are shared with every family and defined in
:mod:`commodex.instruments.base.diagnostics`.
"""

from __future__ import annotations

from ...base.diagnostics import ComponentStatus, Diagnostic, Severity

__all__ = ["ComponentStatus", "Diagnostic", "Severity"]
