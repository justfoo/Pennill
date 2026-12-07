#!/usr/bin/env python3
"""Pennill publishing pipeline — CLI entry point (stub).

Handles environment check, argument parsing/reporting, and project folder
validation; actual task execution will be added in a later pass.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

METADATA_FILENAMES = ("metadata.yml", "metadata.yaml")
MANUSCRIPT_DIRNAME = "manuscript"
# Manuscript sections, in book order. Each entry maps a canonical key to the
# folder-name pattern it matches (case-insensitive; separators may be an
# underscore, a hyphen, or absent — e.g. c_body, c-Body, and a-FrontCover all
# match). Only the body is required for a project folder to be valid; the
# others are optional but reported when present.
MANUSCRIPT_SECTIONS: dict[str, re.Pattern[str]] = {
    "Front cover": re.compile(r".*front[_-]?cover.*", re.IGNORECASE),
    "Front matter": re.compile(r".*front[_-]?matter.*", re.IGNORECASE),
    "Body": re.compile(r".*body.*", re.IGNORECASE),
    "Back matter": re.compile(r".*back[_-]?matter.*", re.IGNORECASE),
    "Back cover": re.compile(r".*back[_-]?cover.*", re.IGNORECASE),
}
REQUIRED_SECTIONS = ("Body",)


@dataclass
class ProjectInfo:
    """Result of inspecting a candidate Pennill project folder."""

    project_dir: Path
    metadata_file: Path | None = None
    sections: dict[str, Path | None] = field(default_factory=dict)
    section_xml_counts: dict[str, int] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not self.problems

    @property
    def total_xml_count(self) -> int:
        return sum(self.section_xml_counts.values())


def require_venv() -> bool:
    """Return True if running inside a venv; otherwise print the activation hint and return False."""
    if sys.prefix != sys.base_prefix:
        return True
    if sys.platform == "win32":
        hint = 'try running `.venv\\Scripts\\Activate.ps1` for Win11?'
    else:
        hint = "try running `. .venv/bin/activate`?"
    print(f"pennil: venv active : False ({hint})")
    print()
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
    parser.add_argument("output_path", nargs="?", help="optional output path (defaults to ./output/<project_name>)")
    return parser


def _find_metadata_file(project_dir: Path) -> Path | None:
    for name in METADATA_FILENAMES:
        candidate = project_dir / name
        if candidate.is_file():
            return candidate
    return None


def _find_section_dirs(manuscript_dir: Path) -> dict[str, Path | None]:
    """Map each manuscript-section key to its folder (or None if absent)."""
    found: dict[str, Path] = {}
    for entry in sorted(manuscript_dir.iterdir()):
        if not entry.is_dir():
            continue
        for key, pattern in MANUSCRIPT_SECTIONS.items():
            if key not in found and pattern.fullmatch(entry.name):
                found[key] = entry
    return {key: found.get(key) for key in MANUSCRIPT_SECTIONS}


def _count_xml_files(section_dir: Path | None) -> int:
    """Count XML files directly inside *section_dir* (0 if it doesn't exist)."""
    if section_dir is None or not section_dir.is_dir():
        return 0
    return sum(1 for p in section_dir.iterdir() if p.is_file() and p.suffix.lower() == ".xml")


def inspect_project_folder(project_dir: Path) -> ProjectInfo:
    """Validate *project_dir* as a Pennill project folder.

    A valid project folder must contain, at minimum:
      - a metadata.yml or metadata.yaml file in its root directory; and
      - one or more XML files in the manuscript/c_body folder.

    The optional a-FrontCover, b-FrontMatter, d-BackMatter, and e-BackCover
    folders are also located (when present) so their XML file counts can be
    reported alongside the body's.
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
        info.sections = _find_section_dirs(manuscript_dir)
    else:
        info.sections = {key: None for key in MANUSCRIPT_SECTIONS}

    for key, section_dir in info.sections.items():
        count = _count_xml_files(section_dir)
        info.section_xml_counts[key] = count
        if key in REQUIRED_SECTIONS and count == 0:
            if section_dir is None:
                info.problems.append(f"no body folder found under {MANUSCRIPT_DIRNAME}/")
            else:
                info.problems.append(f"no XML files found in {section_dir}")

    return info


def get_default_output_path(input_path: Path) -> Path:
    """Get the default output path for a project."""
    input_name = input_path.name
    return Path("./output") / input_name


def _display_path(path: Path, base_dir: Path | None = None) -> str:
    """Format *path* for verbose display.

    - Absolute paths are shown as-is (with the OS-native separator).
    - Relative paths are made relative to *base_dir* (default: cwd), then
      prefixed with ``./`` or ``.\\`` so they're clearly relative.
    - If a path can't be expressed relative to *base_dir* (e.g., different
      Windows drives), the absolute form is used instead.

    Separators always match the OS convention of the running interpreter.
    """
    if base_dir is None:
        base_dir = Path.cwd()
    if path.is_absolute():
        return str(path)
    try:
        rel = path.relative_to(base_dir).as_posix()
    except ValueError:
        # Can't express relative to base_dir (e.g., different drives on Windows);
        # fall back to the absolute form.
        return str(path)
    if not rel.startswith("./") and not rel.startswith(".\\"):
        rel = f"./{rel}"
    # Use os.sep so the separator matches the running OS convention, then
    # re-wrap in Path() only to normalize (no-op on already-normalized paths).
    return str(Path(rel.replace("/", os.sep)))


def _resolve_relative_to_cwd(path: Path, cwd: Path) -> tuple[Path | None, bool]:
    """Resolve *path* to an absolute path and try to express it relative to *cwd*.

    Returns ``(relative_path_or_None, was_absolute_input)``.  If the resolved
    absolute path can be expressed as a sub-path of *cwd*, the first element is
    that relative ``Path``; otherwise it's ``None`` (meaning: show the absolute
    form).  The second element indicates whether the original input was already
    absolute.
    """
    if path.is_absolute():
        return None, True
    resolved = path.resolve()
    try:
        rel = resolved.relative_to(cwd)
    except ValueError:
        return None, False
    return rel, False


def main(argv: list[str] | None = None) -> int:
    if not require_venv():
        return 1

    args = build_parser().parse_args(argv)

    if args.verbose:
        input_path = Path(args.input_path)
        cwd = Path.cwd()

        # Resolve the input path relative to cwd so that downstream display
        # (and section paths derived from it) are consistently rooted there.
        rel_input, _ = _resolve_relative_to_cwd(input_path, cwd)
        resolved_input = input_path.resolve() if not input_path.is_absolute() else input_path

        print("pennil (args)")
        print(f"  Task          : {args.task}")

        # Input path with existence status
        input_status = "exists" if input_path.exists() else "ERROR"
        if rel_input is not None:
            input_display = _display_path(rel_input, base_dir=cwd)
        elif resolved_input.is_absolute():
            input_display = str(resolved_input)
        else:
            input_display = str(input_path)
        print(f"  Input path    : {input_display} ({input_status})")

        # Handle output path
        if args.output_path:
            output_path = Path(args.output_path)
            output_status = "exists" if output_path.exists() else "new"
            rel_output, _ = _resolve_relative_to_cwd(output_path, cwd)
            resolved_output = output_path.resolve() if not output_path.is_absolute() else output_path
            if rel_output is not None:
                output_display = _display_path(rel_output, base_dir=cwd)
            elif resolved_output.is_absolute():
                output_display = str(resolved_output)
            else:
                output_display = str(output_path)
            print(f"  Output path   : {output_display} ({output_status})")
        else:
            output_path = get_default_output_path(input_path)
            rel_output, _ = _resolve_relative_to_cwd(output_path, cwd)
            resolved_output = output_path.resolve() if not output_path.is_absolute() else output_path
            if rel_output is not None:
                output_display = _display_path(rel_output, base_dir=cwd)
            elif resolved_output.is_absolute():
                output_display = str(resolved_output)
            else:
                output_display = str(output_path)
            print(f"  Output path   : {output_display} (new, default)")

        print(f"  Force?        : {args.force}")
        print(f"  Verbose?      : {args.verbose}")

        info = inspect_project_folder(input_path)
        if not info.is_valid:
            print(
                f"error: the supplied directory is an invalid Pennil project folder:",
                file=sys.stderr,
            )
            for problem in info.problems:
                print(f"  - {problem}", file=sys.stderr)
            return 1

        # Use the resolved input path as the base for section display so that
        # section paths are consistently rooted at the same place.
        if rel_input is not None:
            section_base = cwd / rel_input
        else:
            section_base = resolved_input

        print()
        print("pennil (project)")
        print(f"  Metadata      : {info.metadata_file.name}")
        print()
        for key in MANUSCRIPT_SECTIONS:
            section_dir = info.sections.get(key)
            count = info.section_xml_counts[key]
            if section_dir is None:
                print(f"  {key:<14}: (not present)")
            else:
                # Build the display path relative to cwd, with ./ or .\ prefix.
                try:
                    rel_section = section_dir.relative_to(cwd)
                    section_display = _display_path(rel_section, base_dir=cwd)
                except ValueError:
                    section_display = str(section_dir)
                print(f"  {key:<14}: {count:>2} XML file(s) in {section_display}\\")

        manuscript_dir = section_base / MANUSCRIPT_DIRNAME
        try:
            rel_manuscript = manuscript_dir.relative_to(cwd)
            manuscript_display = _display_path(rel_manuscript, base_dir=cwd)
        except ValueError:
            manuscript_display = str(manuscript_dir)
        print(f"          total : {info.total_xml_count} XML file(s) in {manuscript_display}\\")
        print()
        print("  The project folder appears to be valid.")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
