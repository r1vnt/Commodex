"""Resolve the benchmark window independently of delivery."""

from .tenors import resolve_forward_tenor


def resolve_forward_pricing_period(value, *, context):
    return resolve_forward_tenor(value, context=context, purpose="pricing")
