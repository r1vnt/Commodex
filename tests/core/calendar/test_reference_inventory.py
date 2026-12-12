"""Reference integrity includes the inventory as well as individual hashes."""

import json
from hashlib import sha256

import pytest

from commodex.core.calendar.exchanges import validation


def test_checksum_inventory_rejects_unmanifested_files_and_accepts_windows_newlines(
    tmp_path, monkeypatch
):
    root = tmp_path / "reference_data"
    (root / "manifests").mkdir(parents=True)
    data = b'{\r\n"schema_version": "1.0"\r\n}\r\n'
    (root / "data.json").write_bytes(data)
    digest = sha256(data.replace(b"\r\n", b"\n")).hexdigest()
    manifest = {
        "schema_version": "1.0",
        "algorithm": "sha256-utf8-lf",
        "records": [{"path": "data.json", "sha256": digest}],
    }
    path = root / "manifests/checksums.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(validation, "files", lambda package: tmp_path)
    assert validation.validate_reference_data()["files_checked"] == 1
    (root / "unreviewed.json").write_bytes(data)
    with pytest.raises(ValueError, match="inventory mismatch"):
        validation.validate_reference_data()
    manifest["records"].append({"path": "unreviewed.json", "sha256": digest})
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert validation.validate_reference_data()["files_checked"] == 2
    (root / "unreviewed.json").write_text('{"schema_version":"2.0"}')
    with pytest.raises(ValueError, match="integrity failure"):
        validation.validate_reference_data()
