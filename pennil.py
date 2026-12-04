#!/usr/bin/env python3
"""Pennill publishing pipeline — CLI entry point (stub).

Handles environment check + argument parsing/reporting only; actual task
execution will be added in a later pass.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def require_venv() -> bool:
    """Return True if running inside a venv; otherwise print the activation hint and return False."""
    if sys.prefix != sys.base_prefix:
        return True
    if sys.platform == "win32":
        hint = 'try running `\\.venv\\Scripts\\Activate.ps1` for Win11?'
    else:
        hint = "try running `. .venv/bin/activate`?"
    print(f"pennil: venv active : False ({hint})")
    return False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pennil",
        description="Pennill publishing pipeline (task execution pending)",
    )
    # Optional switches (-h/--help is provided automatically by argparse).
    parser.add_argument("-f", "--force", action="store_true", help="force the operation, overwriting existing output")
    parser.add_argument("-v", "--verbose", action="store_true", help="enable verbose output")
    # Required positional arguments.
    parser.add_argument("task", choices=("prepress", "publish"), help="pipeline task to run: prepress | publish")
    parser.add_argument("input_path", help="path to the input (any valid path)")
    return parser


def main(argv: list[str] | None = None) -> int:
    if not require_venv():
        return 1

    args = build_parser().parse_args(argv)

    input_path = Path(args.input_path)
    print("pennil (args)")
    print(f"  task       : {args.task}")
    print(f"  input_path : {args.input_path}")
    print(f"               exists={input_path.exists()} resolved={input_path.resolve()}")
    print(f"  force      : {args.force}")
    print(f"  verbose    : {args.verbose}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
