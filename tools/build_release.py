"""Validate text metadata and build an installable archive without test files."""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "aquarius"


def build() -> None:
    manifest = json.loads((COMPONENT / "manifest.json").read_text(encoding="utf-8"))
    for path in COMPONENT.rglob("*.json"):
        json.loads(path.read_text(encoding="utf-8"))
    for path in COMPONENT.glob("*.py"):
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for key in ("en", "ru"):
        translated = json.loads((COMPONENT / "translations" / f"{key}.json").read_text(encoding="utf-8"))
        assert translated["config"]["step"]["standard"]["data"]["password"]
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    target = output / f"aquarius-{manifest['version']}.zip"
    files = sorted(path for path in COMPONENT.rglob("*") if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc")
    files += [ROOT / "README.md", ROOT / "LICENSE", ROOT / "CHANGELOG.md", ROOT / "docs" / "protocol-notes.md", ROOT / "docs" / "testing.md", ROOT / "docs" / "scheduling.md", ROOT / "dashboards" / "aquarius.yaml"]
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(ROOT).as_posix())
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (output / (target.name + ".sha256")).write_text(f"{digest}  {target.name}\n", encoding="ascii")
    print(f"Created {target.name}: {len(files)} files, {target.stat().st_size} bytes")
    print(f"SHA256 {digest}")


if __name__ == "__main__":
    build()
