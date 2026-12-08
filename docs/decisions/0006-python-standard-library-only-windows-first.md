---
id: "0006"
title: "Python standard library only, Windows first"
status: accepted
date: 2026-12-07
---

## Context

The owner works on Windows 11. The factory's scripts must run wherever Claude Code runs, without a build step, a package install or a virtual environment, because the person who maintains it is not a developer and every dependency is something that can break on an update.

## Decision

Python 3.11 or newer with the standard library only. No `pip install`. Paths go through `pathlib`, every file is read and written with an explicit `encoding="utf-8"`, and anything written to JSON or Markdown uses forward slashes. Line endings are LF everywhere. The CLI never uses `shell=True`; the only program it ever runs is `git`, for the backup commit. It must not use `fcntl`, `lsof`, `os.fork` or POSIX-only signals: locks use exclusive file creation. The entry point is `cli/agentfactory.py`, never under a top-level `bin/` folder, which blocks installation on some Claude surfaces, with two thin launchers (`agentfactory` for POSIX shells, `agentfactory.cmd` for Windows).

## Alternatives considered

- **Node.js or a compiled binary.** A runtime or a build to ship and update.
- **Third-party packages.** Convenient, but they need an install step and their own updates and security fixes.
- **Shell scripts.** Not portable to Windows and poor at JSON.

## Consequences

- Linux and macOS work as well, tested less.
- A small stdlib parser handles the restricted frontmatter subset instead of a YAML library, so frontmatter stays flat.
- Anything that needs a network or a service is out of the CLI by design (see ADR 0007).
