#!/usr/bin/env python3
"""Pennill publishing pipeline — CLI entry point (stub).

This is intentionally minimal for now: it only exists so the local venv can be
verified end-to-end (`python pennil.py --version`). The real command scaffold
will replace this.
"""

from __future__ import annotations

import argparse
import platform
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="pennil",
        description="Pennill publishing pipeline (scaffold pending)",
    )
    parser.add_argument("--version", action="store_true", help="print version and environment info")
    args = parser.parse_args(argv)

    if not args.version:
        parser.print_help()
        return 0

    in_venv = sys.prefix != sys.base_prefix
    if in_venv:
        venv_status = "True"
    elif sys.platform == "win32":
        venv_status = 'False (try running `\\.venv\\Scripts\\Activate.ps1` for Win11?)'
    else:
        venv_status = "False (try running `. .venv/bin/activate`?)"

    print("pennil (env check)")
    print(f"  python      : {platform.python_version()} ({sys.executable})")
    print(f"  venv active : {venv_status}")
    print(f"  platform    : {platform.platform()}-{platform.machine()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
