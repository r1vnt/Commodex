"""Command-line interface for Commodex conversions, quote parsing, route introspection, and schemas."""
from __future__ import annotations

import argparse
from decimal import Decimal
import json
import sys
from typing import Any


def _resolve_cli_assay(spec: str | None) -> Any:
    if spec is None:
        return None
    import commodex.core.units as cu
    from commodex.core.units import advanced as adv

    if "." in spec:
        cls_name, method_name = spec.split(".", 1)
        cls = getattr(cu, cls_name, None) or getattr(adv, cls_name, None)
        if cls is None or not hasattr(cls, method_name):
            raise ValueError(f"Unknown assay preset {spec!r}.")
        return getattr(cls, method_name)()
    from commodex.core.units.identifiers import default_assay_for_identifier

    return default_assay_for_identifier(spec)


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="commodex-convert", description="Commodex unit conversion and introspection CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_conv = sub.add_parser("convert", help="Convert a commodity quantity between units")
    p_conv.add_argument("magnitude", help="Numeric magnitude (parsed as exact Decimal)")
    p_conv.add_argument("source_unit", help="Source unit expression")
    p_conv.add_argument("target_unit", help="Target unit expression")
    p_conv.add_argument("--assay", default=None, help="Assay preset (e.g. CrudeAssay.brent) or commodity identifier")
    p_conv.add_argument("--basis", default=None, help="Heating basis (lhv, hhv, ncv, gcv)")
    p_conv.add_argument("--policy", default="strict", choices=("strict", "research", "legacy"))
    p_conv.add_argument("--position", action="store_true", help="Treat negative magnitudes as signed PositionQuantity")
    p_conv.add_argument("--metadata", action="store_true", help="Include full ConversionResult provenance")
    p_conv.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")

    p_parse = sub.add_parser("parse", help="Parse a market quote or quantity string")
    p_parse.add_argument("expression", help="Market expression, e.g. '75.50 $/bbl'")
    p_parse.add_argument("--json", action="store_true", dest="as_json")

    p_insp = sub.add_parser("inspect", help="Introspect conversion route and required metadata")
    p_insp.add_argument("source_unit")
    p_insp.add_argument("target_unit")
    p_insp.add_argument("--assay", default=None)
    p_insp.add_argument("--policy", default="strict", choices=("strict", "research", "legacy"))
    p_insp.add_argument("--json", action="store_true", dest="as_json")

    p_expl = sub.add_parser("explain", help="Explain why a conversion succeeds or fails")
    p_expl.add_argument("source_unit")
    p_expl.add_argument("target_unit")
    p_expl.add_argument("--assay", default=None)
    p_expl.add_argument("--policy", default="strict", choices=("strict", "research", "legacy"))
    p_expl.add_argument("--json", action="store_true", dest="as_json")

    p_id = sub.add_parser("id", help="Resolve HS, ISIN, FIGI, or vendor commodity identifiers")
    p_id.add_argument("identifier")
    p_id.add_argument("--scheme", default=None)
    p_id.add_argument("--vendor", default=None)

    p_schema = sub.add_parser("schema", help="Export Draft 2020-12 JSON Schema")
    p_schema.add_argument("name", nargs="?", default="Quantity", help="Schema name (e.g. Quantity, ConversionResult, CrudeAssay)")

    return parser


def run_cli(argv: list[str] | None = None, *, stdout: Any = None, stderr: Any = None) -> int:
    """Execute the Commodex CLI and return an exit status code (0 = ok, 1 = domain error)."""
    out = sys.stdout if stdout is None else stdout
    err = sys.stderr if stderr is None else stderr
    parser = build_cli_parser()
    args = parser.parse_args(argv)

    try:
        import commodex.core.units as u
        from commodex.core.units.identifiers import resolve_identifier
        from commodex.core.units.introspection import explain_conversion, inspect_conversion_route
        from commodex.core.units.precision import format_ieee754
        from commodex.core.units.serialisation import export_json_schemas, quantity_to_dict

        if args.command == "convert":
            assay = _resolve_cli_assay(args.assay)
            raw_q = u.Q_(Decimal(args.magnitude), u.parse_unit(args.source_unit))
            qty_in: Any = u.PositionQuantity(raw_q) if args.position else raw_q
            res = u.convert(
                qty_in,
                args.target_unit,
                assay=assay,
                basis=args.basis,
                policy=args.policy,
                return_metadata=args.metadata,
            )
            if args.metadata:
                payload = res.to_dict()
                print(json.dumps(payload, indent=2) if args.as_json else f"{format_ieee754(res.quantity)} [{res.classification}]", file=out)
            else:
                q_out = res.quantity if hasattr(res, "quantity") else res
                if args.as_json:
                    print(json.dumps(quantity_to_dict(q_out, include_metadata=True), indent=2), file=out)
                else:
                    print(format_ieee754(q_out), file=out)
            return 0

        if args.command == "parse":
            parsed = u.parse_quantity(args.expression)
            if args.as_json:
                print(json.dumps(quantity_to_dict(parsed, include_metadata=True), indent=2), file=out)
            else:
                print(f"{parsed.magnitude} {parsed.units}", file=out)
            return 0

        if args.command == "inspect":
            assay = _resolve_cli_assay(args.assay)
            plan = inspect_conversion_route(args.source_unit, args.target_unit, assay=assay, policy=args.policy)
            payload = {
                "source_unit": plan.source_unit,
                "target_unit": plan.target_unit,
                "supported": plan.supported,
                "handler": plan.handler,
                "classification": plan.classification,
                "steps": list(plan.steps),
                "required_metadata": [r.parameter for r in plan.required_metadata if r.required],
                "missing_metadata": list(plan.missing_metadata),
                "policy_notes": list(plan.policy_notes),
            }
            print(json.dumps(payload, indent=2) if args.as_json else f"supported={plan.supported} handler={plan.handler} steps={plan.steps}", file=out)
            return 0 if plan.supported else 1

        if args.command == "explain":
            assay = _resolve_cli_assay(args.assay)
            expl = explain_conversion(args.source_unit, args.target_unit, assay=assay, policy=args.policy)
            payload = {
                "convertible": expl.convertible,
                "error_code": expl.error_code,
                "summary": expl.summary,
                "remediation": list(expl.remediation),
                "missing_metadata": list(expl.missing_metadata),
            }
            print(json.dumps(payload, indent=2) if args.as_json else expl.summary, file=out)
            return 0

        if args.command == "id":
            records = resolve_identifier(args.identifier, scheme=args.scheme, vendor=args.vendor)
            payload_list = [
                {
                    "commodity_id": r.commodity_id,
                    "name": r.name,
                    "sector": r.sector,
                    "canonical_unit": r.canonical_unit,
                    "hs_codes": list(r.hs_codes),
                    "isins": list(r.isins),
                    "figis": list(r.figis),
                }
                for r in records
            ]
            print(json.dumps(payload_list, indent=2), file=out)
            return 0

        schemas = export_json_schemas()
        if args.name not in schemas:
            raise KeyError(f"Unknown schema {args.name!r}; available: {sorted(schemas)[:10]}...")
        print(json.dumps(schemas[args.name], indent=2), file=out)
        return 0
    except Exception as exc:
        print(f"ERROR [{type(exc).__name__}]: {exc}", file=err)
        return 1


def main(argv: list[str] | None = None) -> None:
    raise SystemExit(run_cli(argv))


__all__ = ("build_cli_parser", "main", "run_cli")
