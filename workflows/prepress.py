"""Prepress workflow — placeholder.

Invoked first for every task (both "prepress" and "publish").  The actual
prepress logic will be developed in a later pass; for now this module only
confirms it was invoked, echoing the workflow name and the force switch.
"""

from __future__ import annotations


def run(force: bool) -> None:
    """Placeholder implementation of the prepress workflow.

    Args:
        force: Value of the -f/--force command-line switch; passed through so
            future implementations can honor it (e.g., overwriting existing
            output).
    """
    print(f"Workflow: Prepress, Force: {force}")