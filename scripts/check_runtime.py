"""Offline dependency check; never reads credentials or opens a browser."""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import json
import re
import sys


REQUIRED = {
    "requests": "2.31.0",
    "playwright": "1.40.0",
    "keyring": "25.0.0",
    "cryptography": "42.0.0",
}


def version_parts(value: str) -> tuple[int, int, int]:
    match = re.match(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?", value)
    if not match:
        raise ValueError("Unrecognized installed package version")
    return tuple(int(part or 0) for part in match.groups())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-only", action="store_true")
    args = parser.parse_args()
    errors = []
    packages = {}
    if sys.version_info < (3, 11):
        errors.append("Python 3.11 or newer is required")
    if not args.python_only:
        for name, minimum in REQUIRED.items():
            try:
                installed = importlib.metadata.version(name)
                available = importlib.util.find_spec(name) is not None
                supported = version_parts(installed) >= version_parts(minimum)
            except (importlib.metadata.PackageNotFoundError, ValueError, ImportError):
                installed, available, supported = None, False, False
            packages[name] = {"installed": installed, "minimum": minimum, "available": available}
            if not available or not supported:
                errors.append(f"{name}>={minimum} is missing or unsupported")
    print(json.dumps({"ok": not errors, "python": sys.executable,
                      "python_version": sys.version.split()[0],
                      "packages": packages, "errors": errors}, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
