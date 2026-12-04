#!/usr/bin/env python3
"""Pennill publishing pipeline — CLI entry point (stub).

Handles environment check, argument parsing/reporting, and project folder
validation; actual task execution will be added in a later pass.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

METADATA_FILENAMES = ("metadata.yml", "metadata.yaml")
MANUSCRIPT_DIRNAME = "manuscript"
# Accepts c_body, c-Body, C_BODY, ... — the sample project uses "c-Body".
C_BODY_PATTERN = re.compile(r"c[_-]body", re.IGNORECASE)


@dataclass
class ProjectInfo:
    """Result of inspecting a candidate Pennill project folder."""

    project_dir: Path
    metadata_file: Path | None = None
    c_body_dir: Path | None = None
    xml_files: list[Path] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not self.problems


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


def _find_metadata_file(project_dir: Path) -> Path | None:
    for name in METADATA_FILENAMES:
        candidate = project_dir / name
        if candidate.is_file():
            return candidate
    return None


def _find_c_body_dir(manuscript_dir: Path) -> Path | None:
    """Locate the manuscript body folder (c_body, c-Body, etc.)."""
    for entry in sorted(manuscript_dir.iterdir()):
        if entry.is_dir() and C_BODY_PATTERN.fullmatch(entry.name):
            return entry
    return None


def inspect_project_folder(project_dir: Path) -> ProjectInfo:
    """Validate *project_dir* as a Pennill project folder.

    A valid project folder must contain, at minimum:
      - a metadata.yml or metadata.yaml file in its root directory; and
      - one or more XML files in the manuscript/c_body folder.
    """
    info = ProjectInfo(project_dir=project_dir)

    if not project_dir.exists():
        info.problems.append(f"directory does not exist: {project_dir}")
        return info
    if not project_dir.is_dir():
        info.problems.append(f"path is not a directory: {project_dir}")
        return info

    info.metadata_file = _find_metadata_file(project_dir)
    if info.metadata_file is None:
        info.problems.append(
            "no metadata.yml or metadata.yaml file found in the project root"
        )

    manuscript_dir = project_dir / MANUSCRIPT_DIRNAME
    if manuscript_dir.is_dir():
        info.c_body_dir = _find_c_body_dir(manuscript_dir)
    if info.c_body_dir is None:
        info.problems.append(f"no body folder found under {MANUSCRIPT_DIRNAME}/")
    else:
        info.xml_files = sorted(
            p
            for p in info.c_body_dir.iterdir()
            if p.is_file() and p.suffix.lower() == ".xml"
        )
        if not info.xml_files:
            info.problems.append(f"no XML files found in {info.c_body_dir}")

    return info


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

    info = inspect_project_folder(input_path)
    if not info.is_valid:
        print(
            f"error: the supplied directory is an invalid Pennill project folder:",
            file=sys.stderr,
        )
        for problem in info.problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    body_rel = info.c_body_dir.relative_to(input_path).as_posix()
    print(f"  metadata   : {info.metadata_file.name}")
    print(f"  body XMLs  : {len(info.xml_files)} in {body_rel}/")
    print("The project folder appears to be valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
