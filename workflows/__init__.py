"""Pennill workflow package.

Each module in this package implements one pipeline workflow (prepress, web,
epub, print).  Every workflow exposes a ``run(force: bool)`` function; the
CLI entry point (pennil.py) imports and invokes them according to the task
and the project's metadata 'output' list.

Workflow invocation order (see pennil.main):
    prepress -> web -> epub -> print
"""