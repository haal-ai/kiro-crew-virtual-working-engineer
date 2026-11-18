"""Verify vendored bytes and Python syntax without executing the auth modules."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-sources", action="store_true",
                        help="Also compare current original worktree bytes")
    parser.add_argument("--source-root", action="append", default=[], metavar="GROUP=PATH",
                        help="Private source root for an optional upstream comparison")
    args = parser.parse_args()
    source_roots = {}
    for value in args.source_root:
        group, separator, path = value.partition("=")
        if not separator or not group or not path:
            parser.error("--source-root requires GROUP=PATH")
        source_roots[group] = Path(path).expanduser()
    manifest = json.loads((ROOT / "docs/source-provenance.json").read_text(encoding="utf-8"))
    errors = []
    checked = 0
    parsed = 0
    for entry in manifest["included_files"]:
        relative = Path(entry["path"])
        if relative.is_absolute() or ".." in relative.parts:
            errors.append(f"Unsafe manifest path: {relative}")
            continue
        path = ROOT / relative
        if not path.is_file() or path.is_symlink():
            errors.append(f"Snapshot file missing or symlinked: {relative}")
            continue
        raw = path.read_bytes()
        if len(raw) != entry["bytes"] or hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            errors.append(f"Snapshot hash mismatch: {relative}")
        if path.suffix == ".py":
            try:
                ast.parse(raw, filename=str(path))
                parsed += 1
            except SyntaxError as exc:
                errors.append(f"Python syntax error: {relative}:{exc.lineno}")
        if args.check_sources:
            root = source_roots.get(entry["source_group"])
            source_relative = Path(entry["source"])
            if root is None:
                errors.append(f"Source root not configured for {entry['source_group']}")
            elif source_relative.is_absolute() or ".." in source_relative.parts:
                errors.append(f"Unsafe source path: {relative}")
            else:
                source = root / source_relative
                if not source.is_file() or source.read_bytes() != raw:
                    errors.append(f"Current upstream bytes differ: {relative}")
        checked += 1
    print(json.dumps({"ok": not errors, "files_checked": checked,
                      "python_modules_parsed": parsed,
                      "sources_compared": args.check_sources, "errors": errors}, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
