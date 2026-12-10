"""Prepress workflow.

Always dispatched first by the pennill CLI entry point (for both the
"prepress" and "publish" tasks).  Its job is to assemble the fragmented XML
files found in the project's manuscript section folders into a single,
canonical XML document:

    <output_path>/prepress/prepress-pennill.xml

Assembly rules:

  * Fragments are read from each manuscript section folder (in sorted
    filename order) and wrapped in the matching structural element —
    ``front-matter``, ``body``, or ``back-matter``.  Front-cover and back-cover
    fragments sit directly under ``book`` (they have no wrapper of their own).
  * Every fragment's XML declaration (and any other processing instruction,
    such as the per-fragment ``<?xml-model ...?>`` schema hint) is stripped by
    regex before concatenation.
  * The assembled document is wrapped once in a single canonical XML
    declaration that references the pennill RelaxNG schema via its canonical
    URL.

The workflow receives the already-computed :class:`ProjectInfo` from the CLI so
nothing has to be re-derived, plus the resolved output path and the verbose /
force switches.  Returns ``True`` on success or ``False`` if the user declined
to overwrite an existing document (without ``--force``).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

# Import ProjectInfo only for type-hint clarity; guarded so this module stays
# importable even if pennill.py's import surface changes.  The dataclass is not
# instantiated here, so a missing symbol never breaks runtime behaviour.
try:  # pragma: no cover - purely for typing convenience
    from pennill import ProjectInfo  # type: ignore
except Exception:  # pragma: no cover
    ProjectInfo = None  # type: ignore


# Name of the subfolder (under the output path) that holds prepress results.
PREPRESS_DIRNAME = "prepress"

# Standardized filename for the assembled canonical document.  It lives in its
# own per-book folder, so a fixed name is safe from collisions.
OUTPUT_FILENAME = "prepress-pennill.xml"


# Matches an XML declaration, e.g. <?xml version="1.0" encoding="UTF-8"?>.
_XML_DECL_RE = re.compile(r"<\?xml\b[^>]*\?>", re.IGNORECASE)

# Matches any other processing instruction (e.g. the per-fragment
# <?xml-model ...?> schema hint).  Stripping these keeps the assembled document
# clean; a single canonical declaration is added back at the end instead.
_PROCESSING_INSTR_RE = re.compile(r"<\?.*?\?>", re.DOTALL)


def _strip_declarations(text: str) -> str:
    """Remove all XML declarations and processing instructions from *text*.

    Both the standard ``<?xml ... ?>`` declaration and any other processing
    instruction (such as a fragment's ``<?xml-model ...?>`` hint) are removed,
    along with leading/trailing whitespace they may leave behind.  The result is
    just element markup, ready to be concatenated or wrapped.
    """
    text = _XML_DECL_RE.sub("", text)
    text = _PROCESSING_INSTR_RE.sub("", text)
    return text.strip()


def _read_fragments(section_dir: Path | None) -> list[str]:
    """Read and clean every XML fragment directly inside *section_dir*.

    Fragments are read in sorted filename order for deterministic output.  Each
    fragment's declarations/processing instructions are stripped via
    :func:`_strip_declarations`.  A missing or ``None`` directory yields an
    empty list, so callers never need to guard against absent sections.
    """
    if section_dir is None or not section_dir.is_dir():
        return []

    fragments: list[str] = []
    for entry in sorted(section_dir.iterdir()):
        if not (entry.is_file() and entry.suffix.lower() == ".xml"):
            continue
        try:
            raw = entry.read_text(encoding="utf-8-sig")
        except OSError as exc:  # pragma: no cover - environment problem
            print(f"pennill: could not read {entry}: {exc}", file=sys.stderr)
            continue
        cleaned = _strip_declarations(raw)
        if cleaned:
            fragments.append(cleaned)
    return fragments


def _wrap(element_name: str, fragments: list[str]) -> str:
    """Wrap *fragments* in a single ``<element_name> ... </element_name>`` block.

    Returns an empty string when there are no fragments (so absent sections
    contribute nothing to the assembled document).  Fragments are joined with
    blank lines for readability.
    """
    if not fragments:
        return ""
    inner = "\n\n".join(fragments)
    return f"<{element_name}>\n{inner}\n</{element_name}>"


def _confirm_overwrite(output_file: Path, verbose: bool) -> bool:
    """Interactively ask whether it's OK to replace an existing *output_file*.

    Returns ``True`` when the user agrees (or there is nothing to overwrite),
    ``False`` when they decline.  Only consulted when ``--force`` is unset and
    the target file already exists.
    """
    if not output_file.exists():
        return True

    answer = input(
        f"pennill: {output_file} already exists. Overwrite it? [y/N] "
    ).strip().lower()
    confirmed = answer in ("y", "yes")
    if verbose or not confirmed:
        print(
            "  Overwriting existing document."
            if confirmed
            else "  Keeping the existing document; skipping prepress output."
        )
    return confirmed


def run(
    info,
    output_path: Path,
    force: bool = False,
    verbose: bool = False,
) -> bool:
    """Assemble the project's manuscript fragments into one canonical XML file.

    Args:
        info: The :class:`ProjectInfo` produced by ``pennill.inspect_project_folder``.
            Its ``sections`` mapping is used to locate each manuscript folder; no
            filesystem re-discovery is performed here.
        output_path: The resolved output directory for this run (as determined by
            the CLI).  The assembled document is written to
            ``<output_path>/prepress/prepress-pennill.xml``.
        force: Value of the -f/--force switch.  When set, an existing output file
            is deleted and rebuilt from scratch without prompting.  When unset and
            a file already exists, the user is asked interactively first.
        verbose: Value of the -v/--verbose switch; enables step-by-step messages.

    Returns:
        ``True`` on success (the canonical document is present in the output
        folder), or ``False`` if the run was skipped because the user declined to
        overwrite an existing document.
    """
    prepress_dir = Path(output_path) / PREPRESS_DIRNAME
    output_file = prepress_dir / OUTPUT_FILENAME

    def log(message: str) -> None:
        if verbose:
            print(f"  [prepress] {message}")

    # ---- Overwrite handling -------------------------------------------------
    if force:
        if output_file.exists():
            try:
                output_file.unlink()
                log(f"Removed existing document (force): {output_file}")
            except OSError as exc:  # pragma: no cover - environment problem
                print(
                    f"pennill: could not remove existing {output_file}: {exc}",
                    file=sys.stderr,
                )
                return False
        else:
            log("No existing document to replace.")
    elif not _confirm_overwrite(output_file, verbose):
        # User declined; leave the existing file untouched and skip assembly.
        return False

    # ---- Gather fragments per section --------------------------------------
    sections = getattr(info, "sections", {}) or {}

    front_cover_fragments = _read_fragments(sections.get("Front cover"))
    front_matter_fragments = _read_fragments(sections.get("Front matter"))
    body_fragments = _read_fragments(sections.get("Body"))
    back_matter_fragments = _read_fragments(sections.get("Back matter"))
    back_cover_fragments = _read_fragments(sections.get("Back cover"))

    log(f"Front cover : {len(front_cover_fragments)} fragment(s)")
    log(f"Front matter: {len(front_matter_fragments)} fragment(s)")
    log(f"Body        : {len(body_fragments)} fragment(s)")
    log(f"Back matter : {len(back_matter_fragments)} fragment(s)")
    log(f"Back cover  : {len(back_cover_fragments)} fragment(s)")

    # ---- Wrap sections in their structural elements ------------------------
    front_cover_block = "\n\n".join(front_cover_fragments)
    front_matter_block = _wrap("front-matter", front_matter_fragments)
    body_block = _wrap("body", body_fragments)
    back_matter_block = _wrap("back-matter", back_matter_fragments)
    back_cover_block = "\n\n".join(back_cover_fragments)

    # ---- Assemble the <book> element ---------------------------------------
    book_children: list[str] = []
    if front_cover_block:
        book_children.append(front_cover_block)
    if front_matter_block:
        book_children.append(front_matter_block)
    if body_block:
        book_children.append(body_block)
    if back_matter_block:
        book_children.append(back_matter_block)
    if back_cover_block:
        book_children.append(back_cover_block)

    inner = "\n\n".join(book_children)
    assembled_body = f"<book>\n{inner}\n</book>" if inner else "<book />"

    # ---- Prepend the single canonical declaration --------------------------
    declaration = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<?xml-model '
        'href="https://raw.githubusercontent.com/justfoo/Pennill/refs/heads/main/'
        'pennill-1.0.0.rc5.rng" type="application/xml" '
        'schematypens="http://relaxng.org/ns/structure/1.0"?>'
    )
    document = f"{declaration}\n{assembled_body}\n"

    # ---- Write the output --------------------------------------------------
    try:
        prepress_dir.mkdir(parents=True, exist_ok=True)
        output_file.write_text(document, encoding="utf-8")
    except OSError as exc:  # pragma: no cover - environment problem
        print(f"pennill: could not write {output_file}: {exc}", file=sys.stderr)
        return False

    log(f"Wrote assembled document: {output_file}")
    if verbose:
        print("Workflow: Prepress — complete.")
    else:
        print(f"Workflow: Prepress, wrote {output_file}")
    return True