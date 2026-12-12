"""Reference integrity is separate from independent schedule verification."""

import json
from hashlib import sha256
from importlib.resources import files
from pathlib import PurePosixPath


def validate_reference_data():
    root = files("commodex.core.calendar").joinpath("reference_data")
    manifest = json.loads(
        root.joinpath("manifests", "checksums.json").read_text(encoding="utf-8")
    )
    if (
        manifest.get("schema_version") != "1.0"
        or manifest.get("algorithm") != "sha256-utf8-lf"
    ):
        raise ValueError("Unknown market reference checksum schema.")
    seen = set()
    for record in manifest["records"]:
        name = record["path"]
        path = PurePosixPath(name)
        if (
            path.is_absolute()
            or ".." in path.parts
            or "\\" in name
            or name in seen
            or not path.parts
            or ":" in name
        ):
            raise ValueError("Unsafe or duplicate reference-data path.")
        seen.add(name)
        content = (
            root.joinpath(*path.parts)
            .read_bytes()
            .replace(b"\r\n", b"\n")
            .replace(b"\r", b"\n")
        )
        if sha256(content).hexdigest() != record["sha256"]:
            raise ValueError("Market reference integrity failure: " + name)
        payload = json.loads(content.decode("utf-8"))
        if payload.get("schema_version") != "1.0":
            raise ValueError("Unknown market reference schema: " + name)

    def json_paths(directory, prefix=""):
        for child in directory.iterdir():
            name = prefix + child.name
            if child.is_dir():
                yield from json_paths(child, name + "/")
            elif child.name.endswith(".json"):
                yield name

    bundled = set(json_paths(root)) - {"manifests/checksums.json"}
    if bundled != seen:
        raise ValueError(
            "Reference manifest inventory mismatch: "
            + ", ".join(sorted(bundled ^ seen))
        )
    return {
        "files_checked": len(seen),
        "integrity_valid": True,
        "independent_schedule_verification": False,
    }


def validate_market_registry(registry):
    from .registry import snapshot

    state = snapshot(registry)
    state.calendars.verify_integrity()
    products = {item.product_id for item in state.products}
    markets = {item.market_id for item in state.markets}
    if any(item.market_id not in markets for item in state.products):
        raise ValueError("Product references an unknown market identity.")
    broken = tuple(
        item.mapping_id
        for item in state.mappings
        if item.market_id is not None
        and item.market_id not in markets
        or item.product_id is not None
        and item.product_id not in products
    )
    if broken:
        raise ValueError("Unresolved market/product links: " + ", ".join(broken))
    return True


__all__ = ("validate_market_registry", "validate_reference_data")
