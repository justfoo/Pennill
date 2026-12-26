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
  * Finally, every ``{{token}}`` placeholder in the completed document is
    replaced with the value of the matching top-level key from the project's
    metadata YAML file (e.g. ``{{title}}`` -> "Pennill Sample & Documentation").
    Tokens without a matching metadata key are left untouched and reported as
    warnings so they're easy to spot.
  * Local resources referenced by ``ref="..."`` or ``href="..."`` attributes
    (excluding remote URLs and fragment-only references) are copied into the
    prepress folder and the assembled document is rewritten so those
    attributes point at the copies via relative links.

The workflow receives the already-computed :class:`ProjectInfo` from the CLI so
nothing has to be re-derived, plus the resolved output path and the verbose /
force switches.  Returns ``True`` on success or ``False`` if the user declined
to overwrite an existing document (without ``--force``).
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path
from urllib.parse import unquote

import yaml  # PyYAML — used to read token values from the project's metadata file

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

# Matches a metadata token placeholder like {{title}} or {{year}} in the
# manuscript fragments.  Token names follow identifier rules (letters, digits,
# underscore, hyphen; must not start with a digit).
_TOKEN_RE = re.compile(r"\{\{([A-Za-z_][A-Za-z0-9_-]*)\}\}")

# Matches a ``ref="..."`` or ``href="..."`` attribute (with or without an
# ``xlink:``/``xml:`` namespace prefix).  The value is captured in group 2.
_LOCAL_REF_RE = re.compile(
    r"""(?P<attr>(?:[\w.-]+:)?(?:ref|href))\s*=\s*(?P<quote>["'])(?P<value>[^"']*)(?P=quote)"""
)

# Schemes that mark a reference as remote rather than a local file.
_REMOTE_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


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


def _load_token_map(metadata_file: Path | None) -> dict[str, str]:
    """Load the project's metadata YAML into a token-name -> value string map.

    Only top-level scalar values (str/int/float/bool) are usable as plain-text
    substitutions, so nested structures (lists/dicts such as ``output``) are
    skipped.  Values are converted with ``str()`` (so ``year: 2026`` becomes
    "2026").  Returns an empty dict when *metadata_file* is None or can't be
    read/parsed, so token substitution degrades gracefully to a no-op.
    """
    if metadata_file is None or not metadata_file.is_file():
        return {}
    try:
        with open(metadata_file, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except (OSError, yaml.YAMLError):
        print(
            f"pennill: could not read metadata file {metadata_file}; "
            "skipping token substitution",
            file=sys.stderr,
        )
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        key: str(value)
        for key, value in data.items()
        if isinstance(value, (str, int, float, bool))
    }


def _substitute_tokens(
    document: str, token_map: dict[str, str]
) -> tuple[str, list[str]]:
    """Replace every ``{{key}}`` token in *document* with its mapped value.

    Tokens whose key is missing from *token_map* are left untouched and
    collected (deduplicated, sorted) so the caller can warn about them.  Note
    that a metadata value which itself contains a ``{{...}}`` sequence would be
    reported as unresolved even though it came from the metadata file.

    Metadata values are XML-escaped before substitution to ensure the resulting
    document is well-formed XML.  The following characters are escaped:
      - ``&`` → ``&amp;``
      - ``<`` → ``&lt;``
      - ``>`` → ``&gt;``
      - ``"`` → ``&quot;``
      - ``'`` → ``&apos;``

    Returns:
        A tuple of ``(substituted_text, unresolved_token_names)``.
    """

    def _escape_xml(text: str) -> str:
        """Escape XML reserved characters in *text*."""
        return (
            text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
            .replace("'", "&apos;")
        )

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in token_map:
            # Escape the value before substitution to ensure valid XML
            return _escape_xml(token_map[key])
        return match.group(0)

    substituted = _TOKEN_RE.sub(_replace, document)
    unresolved = sorted({m.group(1) for m in _TOKEN_RE.finditer(substituted)})
    return substituted, unresolved

def _collect_local_resources(
    document: str,
    section_dirs: list[Path | None],
    prepress_dir: Path,
    verbose: bool,
) -> str:
    """Copy locally referenced assets into *prepress_dir* and rewrite links.

    Every ``ref="..."`` / ``href="..."`` attribute value in *document* is
    examined.  Values that are remote (they carry a URL scheme such as
    ``https:``), empty, or fragment-only (``#id``) are left untouched.  For
    everything else the value is treated as a path relative to the manuscript
    section folder it came from; when that file exists it is copied into
    *prepress_dir* (preserving the file name, with a numeric suffix on
    collision) and the attribute is rewritten to a relative link pointing at
    the copy.

    Because the assembled document is flat, the source folder for each
    reference is resolved by trying every known section folder in turn and
    using the first one where the referenced file exists.

    Returns the document with rewritten ``ref``/``href`` attribute values.
    """
    # Map of source file -> destination path inside the prepress folder, so
    # repeated references to the same asset share a single copy.
    copied: dict[Path, Path] = {}

    def _destination_for(source: Path) -> Path:
        """Return the (possibly new) destination path for *source* in prepress."""
        if source in copied:
            return copied[source]
        dest = prepress_dir / source.name
        # Avoid clobbering an unrelated file (or an earlier copy) with the
        # same name by appending -1, -2, ... before the extension.
        counter = 1
        while dest.exists() and dest not in copied.values():
            dest = prepress_dir / f"{source.stem}-{counter}{source.suffix}"
            counter += 1
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                shutil.copy2(source, dest)
        except OSError as exc:  # pragma: no cover - environment problem
            print(
                f"pennill: could not copy resource {source} to {dest}: {exc}",
                file=sys.stderr,
            )
            return dest
        copied[source] = dest
        return dest

    def _rewrite(match: re.Match[str]) -> str:
        value = match.group("value")
        # Skip remote URLs, empty values, and fragment-only references.
        if not value or value.startswith("#") or _REMOTE_SCHEME_RE.match(value):
            return match.group(0)

        # Strip any fragment/query suffix before resolving the file path.
        path_part = re.split(r"[#?]", value, maxsplit=1)[0]
        if not path_part:
            return match.group(0)

        # Resolve the reference against each candidate section folder; use
        # the first one where the file actually exists.
        resolved: Path | None = None
        for section_dir in section_dirs:
            if section_dir is None:
                continue
            candidate = (section_dir / unquote(path_part)).resolve()
            if candidate.is_file():
                resolved = candidate
                break
        if resolved is None:
            # Not a local file we can find — leave the reference as-is.
            return match.group(0)

        dest = _destination_for(resolved)
        if not dest.exists():
            # Copy failed earlier; leave the reference untouched.
            return match.group(0)

        # Preserve any fragment suffix (e.g. "image.svg#viewbox").
        suffix = value[len(path_part):]
        relative = dest.relative_to(prepress_dir).as_posix()
        if verbose:
            print(f"  [prepress] Collected resource: {resolved} -> {dest}")
        return f'{match.group("attr")}="{relative}{suffix}"'

    return _LOCAL_REF_RE.sub(_rewrite, document)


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

    # ---- Substitute {{token}} placeholders from project metadata -----------
    token_map = _load_token_map(getattr(info, "metadata_file", None))
    total_tokens = len(_TOKEN_RE.findall(document))
    document, unresolved_tokens = _substitute_tokens(document, token_map)
    log(
        f"Token substitution: {total_tokens - len(unresolved_tokens)} of "
        f"{total_tokens} placeholder(s) resolved from metadata."
    )
    if unresolved_tokens:
        # Surface even in non-verbose mode — leftover tokens almost always mean
        # a missing key in the project's metadata file.
        print(
            "pennill: warning: unresolved token(s) left as-is: "
            + ", ".join(f"{{{{{t}}}}}" for t in unresolved_tokens),
            file=sys.stderr,
        )

    # ---- Collect local resources referenced by ref/href attributes ---------
    # The prepress folder must exist before resources are copied into it.
    try:
        prepress_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:  # pragma: no cover - environment problem
        print(f"pennill: could not create {prepress_dir}: {exc}", file=sys.stderr)
        return False

    section_dirs = [sections.get(key) for key in sections]
    document = _collect_local_resources(
        document, section_dirs, prepress_dir, verbose
    )

    # ---- Write the output --------------------------------------------------
    try:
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
