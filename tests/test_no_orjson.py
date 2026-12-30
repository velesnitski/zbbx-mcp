"""orjson stays out: its advisories have no fixed release (ADR 171)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_not_declared_or_locked():
    assert not re.search(r'"orjson\b', (ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert 'name = "orjson"' not in (ROOT / "uv.lock").read_text(encoding="utf-8")


def test_not_imported():
    pattern = re.compile(r"^\s*(?:import|from)\s+orjson\b", re.MULTILINE)
    offenders = [
        path.name
        for path in (ROOT / "src").rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []
