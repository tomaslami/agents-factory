#!/usr/bin/env python3
"""Entry point of the Agents Factory CLI.

Locates the plugin root from this file's own location (``${CLAUDE_PLUGIN_ROOT}``
is not an environment variable in the Bash tool), puts ``lib/`` on the import
path and hands control to ``lib/agentfactory/cli.py``.

Usage: py -3 "<plugin root>/cli/agentfactory.py" <command> [options]
"""

import sys
from pathlib import Path


def _launch() -> int:
    if sys.version_info < (3, 11):
        sys.stdout.write('{"ok": false, "error": "Python 3.11 or newer is required."}\n')
        sys.stderr.write("agentfactory: Python 3.11 or newer is required.\n")
        return 1
    here = Path(__file__).resolve().parent
    plugin_root = here.parent
    # This folder holds a file named agentfactory.py: drop it from the import path
    # so that `import agentfactory` resolves to the package in lib/.
    sys.path[:] = [p for p in sys.path if not p or Path(p).resolve() != here]
    sys.path.insert(0, str(plugin_root / "lib"))
    from agentfactory.cli import main

    return main(sys.argv[1:], plugin_root=plugin_root)


if __name__ == "__main__":
    sys.exit(_launch())
