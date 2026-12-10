#!/usr/bin/env python3
"""pennill publishing pipeline — CLI entry point (stub).

Handles environment check, argument parsing/reporting, and project folder
validation; actual task execution will be added in a later pass.

Script layout (top to bottom):

  * Constants describing the expected pennill project-folder structure.
  * ``ProjectInfo``: a dataclass holding the result of validating one
    candidate project folder.
  * ``require_venv()``: guard that refuses to run outside a virtualenv.
  * ``build_parser()``: argparse setup for the CLI surface.
  * Helper functions (prefixed with ``_``) used by the validation logic:
    locating metadata files, matching manuscript section folders, and
    counting XML files.
  * ``inspect_project_folder()``: the main validation routine that ties
    the helpers together and produces a ``ProjectInfo``.
  * Path-display helpers (``get_default_output_path``, ``_display_path``,
    ``_resolve_relative_to_cwd``) used only for pretty-printing paths in
    verbose mode.
  * ``main()``: wires everything together — parse args, validate the input
  folder, print a report when ``--verbose`` is given, then dispatch to the
  workflows in the ``workflows/`` package (prepress always; web/epub/print
  per the metadata 'output' list).

A "pennill project folder" is expected to look like this::

    <project>/
        metadata.yml          (or metadata.yaml) — required
        manuscript/
            FrontCover/     (optional; matched loosely, see below)
            FrontMatter/    (optional)
            Body/           (required: must contain >= 1 XML file)
            BackMatter/     (optional)
            BackCover/      (optional)

Section folders are matched by case-insensitive regex patterns rather than
exact names, so ``c_body``, ``c-Body``, and ``body`` all count as the Body.
"""

from __future__ import annotations

import argparse  # CLI argument parsing (task/input/output + -f/-v switches)
import os  # used for os.sep when normalizing display separators
import re  # regex patterns for matching manuscript section folder names
import sys  # exit codes, stderr output, and venv detection via sys.prefix
from dataclasses import dataclass, field  # ProjectInfo is a plain data holder
from pathlib import Path  # all filesystem work uses pathlib

try:
    import yaml  # PyYAML — used to read the project's metadata file
except ImportError as exc:  # pragma: no cover - environment problem, not logic
    print(
        f"pennill: missing dependency ({exc}); try `pip install pyyaml`?",
        file=sys.stderr,
    )
    raise SystemExit(1)

# Pipeline workflows (one module per workflow in the workflows/ package).
# Each exposes a run(force: bool) function; see workflows/__init__.py.
from workflows import epub as epub_workflow  # noqa: E402  (after yaml guard)
from workflows import prepress as prepress_workflow  # noqa: E402
from workflows import print as print_workflow  # noqa: E402
from workflows import web as web_workflow  # noqa: E402


# Filenames (checked in order) that mark the root of a pennill project.
METADATA_FILENAMES = ("metadata.yml", "metadata.yaml")


# Name of the folder (relative to cwd) holding theme subfolders, and the theme
# used when the metadata file doesn't specify one.
THEMES_DIRNAME = "themes"
DEFAULT_THEME = "default"


# Name of the subdirectory that holds the manuscript section folders.
MANUSCRIPT_DIRNAME = "manuscript"


# The valid output formats recognized in a project's metadata 'output' list.
# Each is reported (True/False) in verbose mode depending on whether it
# appears in the metadata file.
VALID_OUTPUT_FORMATS = ("web", "epub", "print")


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


# Sections that must be present (and non-empty) for a project to validate.
REQUIRED_SECTIONS = ("Body",)


@dataclass
class ProjectInfo:
    """Result of inspecting a candidate pennill project folder.

    This is the single return value of ``inspect_project_folder()`` and
    carries everything the caller needs to decide validity and (later) to
    drive task execution: where things were found, how many XML files each
    section holds, and — if anything was wrong — a list of human-readable
    problem descriptions.

    Attributes:
        project_dir: The folder that was inspected (as supplied by the user).
        metadata_file: Path to the metadata.yml/yaml file found in the root,
            or None if no metadata file exists.
        sections: Maps each key of ``MANUSCRIPT_SECTIONS`` (e.g. "Body") to
            the matching folder's Path, or None if that section is absent.
        section_xml_counts: Maps each section key to the number of XML files
            found directly inside it (0 when the section is absent).
        problems: Human-readable descriptions of every validation failure.
            An empty list means the project folder is valid.
    """

    project_dir: Path
    metadata_file: Path | None = None
    sections: dict[str, Path | None] = field(default_factory=dict)
    section_xml_counts: dict[str, int] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        """True when no validation problems were recorded."""
        return not self.problems

    @property
    def total_xml_count(self) -> int:
        """Sum of XML files across all manuscript sections."""
        return sum(self.section_xml_counts.values())


def require_venv() -> bool:
    """Return True if running inside a venv; otherwise print the activation hint and return False.

    A virtualenv is detected by comparing ``sys.prefix`` (the environment's
    install root) with ``sys.base_prefix`` (the base Python install root):
    when they differ, we're running from an isolated environment such as a
    venv.  Running outside a venv is treated as fatal — the caller should
    exit rather than continue — because dependencies may be missing or
    mismatched.
    """
    if sys.prefix != sys.base_prefix:
        return True
    # Not in a venv: print an OS-appropriate activation hint and bail out.
    if sys.platform == "win32":
        hint = "try running `.venv\\Scripts\\Activate.ps1` for Win11?"
    else:
        hint = "try running `. .venv/bin/activate`?"
    print(f"pennill: venv active : False ({hint})")
    print()
    return False


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser.

    The interface is::

        pennill [-f] [-v] <task> <input_path> [output_path]

    where ``task`` is one of "prepress" or "publish", ``input_path`` points
    at a pennill project folder, and ``output_path`` is optional (defaults to
    ./output/<project_name>).  Returns the configured parser; ``main()`` calls
    ``parse_args()`` on it.
    """
    parser = argparse.ArgumentParser(
        prog="pennill",
        description="pennill publishing pipeline (task execution pending)",
    )
    # Optional switches (-h/--help is provided automatically by argparse).
    parser.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="force the operation, overwriting existing output",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="enable verbose output"
    )
    # Required positional arguments.
    parser.add_argument(
        "task",
        choices=("prepress", "publish"),
        help="pipeline task to run: prepress | publish",
    )
    parser.add_argument("input_path", help="path to the input (any valid path)")
    parser.add_argument(
        "output_path",
        nargs="?",
        help="optional output path (defaults to ./output/<project_name>)",
    )
    return parser


def _find_metadata_file(project_dir: Path) -> Path | None:
    """Return the path to the project's metadata file, or None if absent.

    Checks each name in ``METADATA_FILENAMES`` (in order) inside *project_dir*
    and returns the first one that exists as a regular file.  The ordering
    means "metadata.yml" wins over "metadata.yaml" if both are present.
    """
    for name in METADATA_FILENAMES:
        candidate = project_dir / name
        if candidate.is_file():
            return candidate
    return None


def _read_metadata_values(
    metadata_file: Path, keys: tuple[str, ...]
) -> dict[str, object]:
    """Read selected top-level keys from the project's metadata YAML file.

    Returns a dict mapping each requested key to its value from the parsed
    YAML document.  Keys that are absent (or if the file can't be read or
    parsed) map to None so callers never have to guard against KeyErrors.
    """
    values: dict[str, object] = {key: None for key in keys}
    try:
        with open(metadata_file, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except (OSError, yaml.YAMLError):
        return values
    if isinstance(data, dict):
        for key in keys:
            if key in data:
                values[key] = data[key]
    return values


def _find_section_dirs(manuscript_dir: Path) -> dict[str, Path | None]:
    """Map each manuscript-section key to its folder (or None if absent).

    Iterates the immediate subdirectories of *manuscript_dir* in sorted order
    (for deterministic results) and matches each against the regex patterns in
    ``MANUSCRIPT_SECTIONS``.  The first folder that matches a given section's
    pattern wins, so duplicate/ambiguous folders resolve predictably.

    Returns:
        A dict with an entry for *every* key in ``MANUSCRIPT_SECTIONS``, whose
        value is either the matched folder's Path or None when no folder
        matched (or the manuscript directory doesn't exist).
    """
    found: dict[str, Path] = {}
    for entry in sorted(manuscript_dir.iterdir()):
        if not entry.is_dir():
            continue
        for key, pattern in MANUSCRIPT_SECTIONS.items():
            # "key not in found" ensures the first (alphabetically earliest)
            # matching folder is kept even if several folders match one section.
            if key not in found and pattern.fullmatch(entry.name):
                found[key] = entry
    # Normalize to a complete mapping: every section key present, None for misses.
    return {key: found.get(key) for key in MANUSCRIPT_SECTIONS}


def _count_xml_files(section_dir: Path | None) -> int:
    """Count XML files directly inside *section_dir* (0 if it doesn't exist).

    Only immediate children are counted (not recursive), and the suffix check
    is case-insensitive so ".XML" counts too.  A missing or non-directory
    section simply yields 0 rather than raising, keeping callers simple.
    """
    if section_dir is None or not section_dir.is_dir():
        return 0
    return sum(
        1 for p in section_dir.iterdir() if p.is_file() and p.suffix.lower() == ".xml"
    )


def inspect_project_folder(project_dir: Path) -> ProjectInfo:
    """Validate *project_dir* as a pennill project folder.

    A valid project folder must contain, at minimum:
      - a metadata.yml or metadata.yaml file in its root directory; and
      - one or more XML files in the manuscript/c_body folder.

        The optional a-FrontCover, b-FrontMatter, d-BackMatter, and e-BackCover
    folders are also located (when present) so their XML file counts can be
    reported alongside the body's.

    Returns:
        A ``ProjectInfo`` describing what was found; check its ``is_valid``
        property (or empty ``problems`` list) to determine success.  This
        function never raises for bad input — everything is reported through
        ``info.problems`` instead.
    """
    info = ProjectInfo(project_dir=project_dir)

    # Basic sanity checks first; if the path itself is unusable there's no
    # point looking inside it, so we return early with a single problem.
    if not project_dir.exists():
        info.problems.append(f"directory does not exist: {project_dir}")
        return info
    if not project_dir.is_dir():
        info.problems.append(f"path is not a directory: {project_dir}")
        return info

    # Requirement 1: a metadata file in the project root.
    info.metadata_file = _find_metadata_file(project_dir)
    if info.metadata_file is None:
        info.problems.append(
            "no metadata.yml or metadata.yaml file found in the project root"
        )

    # Locate the manuscript section folders (if the manuscript/ dir exists at
    # all).  A missing manuscript directory isn't recorded as a problem here;
    # it will surface below via the required-section check.
    manuscript_dir = project_dir / MANUSCRIPT_DIRNAME
    if manuscript_dir.is_dir():
        info.sections = _find_section_dirs(manuscript_dir)
    else:
        info.sections = {key: None for key in MANUSCRIPT_SECTIONS}

    # Requirement 2 (and reporting data): count XML files per section, and
    # flag any *required* section that is missing or empty.
    for key, section_dir in info.sections.items():
        count = _count_xml_files(section_dir)
        info.section_xml_counts[key] = count
        if key in REQUIRED_SECTIONS and count == 0:
            if section_dir is None:
                # The folder itself doesn't exist.
                info.problems.append(
                    f"no body folder found under {MANUSCRIPT_DIRNAME}/"
                )
            else:
                # Folder exists but contains no XML files.
                info.problems.append(f"no XML files found in {section_dir}")

    return info


def get_default_output_path(input_path: Path) -> Path:
    """Get the default output path for a project.

    When the user doesn't supply an explicit output path, results are written
    to ``./output/<project_name>``, where <project_name> is the input folder's
    name (e.g. input "books/sample-book" -> output "./output/sample-book").
    """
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

    This helper exists so that verbose output shows short, readable paths
    ("./books/sample-book") whenever the target lives under the current working
    directory, and falls back to full absolute paths otherwise (e.g., when the
    user passed a path on a different Windows drive).
    """
    if path.is_absolute():
        # Absolute inputs are displayed as-is; nothing relative to compute.
        return None, True
    resolved = path.resolve()
    try:
        rel = resolved.relative_to(cwd)
    except ValueError:
        # Resolved path is not under cwd — caller should show the absolute form.
        return None, False
    return rel, False


def main(argv: list[str] | None = None) -> int:
    """CLI entry point.

    Flow:
      1. Verify we're running inside a virtualenv (fatal if not).
      2. Parse command-line arguments via ``build_parser()``.
      3. Validate the input folder; on failure, report problems and return 1.
         If ``--verbose``, print an "args" report (task, input/output paths,
         switches) followed by a "project" report (metadata file and per-section
         XML counts).
      4. Dispatch to workflows: prepress always runs first; the web/epub/print
         workflows run only when their format appears in the metadata 'output'
         list.  Each receives the -f/--force switch value.
      5. Return 0 on success or 1 on any failure (no venv / invalid project).

    The workflow modules are currently placeholders; real task execution will
    be developed in a later pass.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]`` via argparse);
            exposed as a parameter mainly so tests can call main() directly.
    """
    # Step 1: refuse to run outside a virtualenv.
    if not require_venv():
        return 1

    args = build_parser().parse_args(argv)

                # Step 2: resolve the input path once, up front.  It's needed both by the
    # verbose report below and by the workflow dispatch at the end of main().
    input_path = Path(args.input_path)

    # Step 3: validate the project folder (needed for both modes).  On failure,
    # list each problem on stderr and exit with a non-zero status.  In verbose
    # mode the problems are also listed again inside the report block below;
    # that duplication is intentional so the full report stands alone.
    info = inspect_project_folder(input_path)

    if args.verbose:
        cwd = Path.cwd()

        # Resolve the input path relative to cwd so that downstream display
        # (and section paths derived from it) are consistently rooted there.
        rel_input, _ = _resolve_relative_to_cwd(input_path, cwd)
        resolved_input = (
            input_path.resolve() if not input_path.is_absolute() else input_path
        )

        # ---- Report section 1: the arguments as parsed -------------------
        print("pennill (args)")
        print(f"  Task          : {args.task}")

        # Input path with existence status.  Prefer the cwd-relative form when
        # available; otherwise fall back to absolute, then to the raw input.
        input_status = "exists" if input_path.exists() else "ERROR"
        if rel_input is not None:
            input_display = _display_path(rel_input, base_dir=cwd)
        elif resolved_input.is_absolute():
            input_display = str(resolved_input)
        else:
            input_display = str(input_path)
        print(f"  Input path    : {input_display} ({input_status})")

        # Output path: either the user-supplied one (status "exists"/"new") or
        # the computed default under ./output/<project_name> (always "new").
        if args.output_path:
            output_path = Path(args.output_path)
            output_status = "exists" if output_path.exists() else "new"
            rel_output, _ = _resolve_relative_to_cwd(output_path, cwd)
            resolved_output = (
                output_path.resolve() if not output_path.is_absolute() else output_path
            )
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
            resolved_output = (
                output_path.resolve() if not output_path.is_absolute() else output_path
            )
            if rel_output is not None:
                output_display = _display_path(rel_output, base_dir=cwd)
            elif resolved_output.is_absolute():
                output_display = str(resolved_output)
            else:
                output_display = str(output_path)
            print(f"  Output path   : {output_display} (new, default)")

        # Echo the boolean switches for completeness.
        print(f"  Force?        : {args.force}")
        # print(f"  Verbose?      : {args.verbose}")

                # ---- Report section 2: project folder validation -----------------
        if not info.is_valid:
            print(
                f"error: the supplied directory is an invalid pennill project folder:",
                file=sys.stderr,
            )
            for problem in info.problems:
                print(f"  - {problem}", file=sys.stderr)
            return 1

        # Use the resolved input path as the base for section display so that
        # section paths are consistently rooted at the same place.  When the
        # input was expressible relative to cwd, rebuild it from cwd + rel so
        # all downstream relative_to() calls succeed; otherwise use the
        # absolute resolved form.
        if rel_input is not None:
            section_base = cwd / rel_input
        else:
            section_base = resolved_input

        print()
        print("pennill (project)")

        # One line per manuscript section, in book order: XML count plus the
        # folder location (or "(not present)" when the section is absent).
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

                # Grand total across all sections, with the manuscript/ directory shown.
        manuscript_dir = section_base / MANUSCRIPT_DIRNAME
        try:
            rel_manuscript = manuscript_dir.relative_to(cwd)
            manuscript_display = _display_path(rel_manuscript, base_dir=cwd)
        except ValueError:
            manuscript_display = str(manuscript_dir)
        print(
            f"          total : {info.total_xml_count} XML file(s) in {manuscript_display}\\"
        )
        print()

        # Metadata file name only (its full path is redundant given the input
        # path shown above).
        print(f"  Metadata      : {info.metadata_file.name}")

                        # Read the 'theme' and 'output' keys from the metadata YAML file for
        # reporting; the same values drive workflow dispatch below.
        meta_values = _read_metadata_values(info.metadata_file, ("theme", "output"))
        theme_value = meta_values["theme"]
        output_value = meta_values["output"]

        print(
            f"    Theme       : {theme_value if theme_value is not None else '(not set)'}"
        )

        # Report each valid output format as True/False depending on whether it
        # appears in the metadata 'output' list.  If the key is missing or isn't
        # a list, every format reports False.
        requested_formats = (
            {str(item).lower() for item in output_value}
            if isinstance(output_value, list)
            else set()
        )
        for fmt in VALID_OUTPUT_FORMATS:
            print(f"    Output {fmt:<5}: {fmt.lower() in requested_formats}")
        print()

        # Validation passed (we returned early above otherwise).
        print("  The project folder appears to be valid.")
        print()

                # ---- Step 4: workflow dispatch ---------------------------------------
    # Determine which output formats were requested from the metadata 'output'
    # list (re-read here so it's available even in non-verbose mode).  If the
    # key is missing or isn't a list, no format is requested and only prepress
    # runs.
    meta_values = _read_metadata_values(info.metadata_file, ("theme", "output"))
    output_value = meta_values["output"]
    requested_formats = (
        {str(item).lower() for item in output_value}
        if isinstance(output_value, list)
        else set()
    )

    # Resolve the output directory once and pass it to every workflow.  The same
    # branch logic used by the verbose report above applies here: use the
    # user-supplied path when given, otherwise the ./output/<project_name> default.
    if args.output_path:
        resolved_output_dir = Path(args.output_path)
    else:
        resolved_output_dir = get_default_output_path(input_path)

    # Prepress always runs first, regardless of task or metadata.  It receives the
    # validated ProjectInfo (so it need not re-derive section locations), the
    # resolved output directory, and both switches.  If prepress reports failure
    # (e.g., the user declined to overwrite an existing document without --force),
    # we stop here rather than running downstream workflows on stale input.
    if not prepress_workflow.run(
        info, resolved_output_dir, force=args.force, verbose=args.verbose
    ):
        return 1

    # The format workflows then run in VALID_OUTPUT_FORMATS order (web -> epub ->
    # print), each only when its format appears in the metadata 'output' list.
    if "web" in requested_formats:
        web_workflow.run(args.force)
    if "epub" in requested_formats:
        epub_workflow.run(args.force)
    if "print" in requested_formats:
        print_workflow.run(args.force)

    return 0


if __name__ == "__main__":
    # Standard CLI entry: run main() and propagate its exit code.
    raise SystemExit(main())
