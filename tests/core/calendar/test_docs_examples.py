"""Verify local links and execute all Python examples in docs/calendar/."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

DOCS_DIR = Path(__file__).resolve().parents[3] / "docs" / "calendar"
_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#\s]+)(?:#[^)\s]*)?\)")
_PYTHON_BLOCK_RE = re.compile(r"```python\s*\n(.*?)```", re.DOTALL)


def _doc_files() -> list[Path]:
    return sorted(DOCS_DIR.glob("*.md"))


@pytest.mark.parametrize("doc_path", _doc_files(), ids=lambda p: p.name)
def test_markdown_local_links_resolve(doc_path: Path) -> None:
    text = doc_path.read_text(encoding="utf-8")
    for target in _LINK_RE.findall(text):
        if "://" in target or target.startswith("mailto:"):
            continue
        resolved = (doc_path.parent / target).resolve()
        assert resolved.exists(), f"{doc_path.name}: broken link {target!r}"


@pytest.mark.parametrize(
    "doc_path",
    [p for p in _doc_files() if "```python" in p.read_text(encoding="utf-8")],
    ids=lambda p: p.name,
)
def test_markdown_python_examples_execute(doc_path: Path) -> None:
    text = doc_path.read_text(encoding="utf-8")
    blocks = _PYTHON_BLOCK_RE.findall(text)
    assert blocks
    namespace: dict[str, object] = {}
    for index, code in enumerate(blocks, start=1):
        exec(compile(code, f"{doc_path.name}#block{index}", "exec"), namespace)  # noqa: S102 -- Execute trusted repository examples, never imported provider data.
