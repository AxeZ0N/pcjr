"""Enforce the strictly upward dependency direction between package layers."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).parents[1]
PACKAGE = ROOT / "pcjr"

RANK = {
    "waveform": 0,
    "ir": 1,
    "cassette": 1,
    "session": 2,
    "cli": 3,
    "apps": 3,
}

HARDWARE_FREE = (
    PACKAGE / "waveform" / "raw.py",
    PACKAGE / "ir" / "codec.py",
    PACKAGE / "cassette" / "framing.py",
    PACKAGE / "cassette" / "modem.py",
)


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _rank(module: str) -> int:
    parts = module.split(".")
    if len(parts) < 2:
        return 0
    return RANK.get(parts[1], 0)


def _component(module: str) -> str:
    parts = module.split(".")
    return parts[1] if len(parts) > 1 else ""


def _imports(path: Path) -> list[str]:
    current = _module_name(path)
    package = current if path.name == "__init__.py" else current.rsplit(".", 1)[0]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    targets: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            targets.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package.split(".") if node.level else []
            if node.module:
                if node.level:
                    base = base[: len(base) - (node.level - 1)]
                base.extend(node.module.split("."))
            elif node.level > 1:
                base = base[: len(base) - (node.level - 1)]
            target = ".".join(base)
            targets.append(target)
    return targets


def test_layers_only_import_downward() -> None:
    violations: list[str] = []
    for path in sorted(PACKAGE.rglob("*.py")):
        current = _module_name(path)
        src_rank = _rank(current)
        src_component = _component(current)
        for target in _imports(path):
            if target != "pcjr" and not target.startswith("pcjr."):
                continue
            dst_rank = _rank(target)
            dst_component = _component(target)
            if dst_rank > src_rank:
                violations.append(f"{current} imports up to {target}")
            elif dst_rank == src_rank and dst_component != src_component:
                violations.append(
                    f"{current} imports across layer to {target}"
                )
    assert violations == []


def test_wire_codecs_do_not_import_pigpio() -> None:
    for path in HARDWARE_FREE:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imported = {
            node.names[0].name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
        } | {
            (node.module or "").split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
        }
        assert "pigpio" not in imported, path
