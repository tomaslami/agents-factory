"""``checkpoint``: the backup commit of a client folder (SPEC section 5.1).

With ``backup.mode: git`` and ``auto_commit``, it scans the client folder first
(refusing, exit 2, while a secret finding exists), then commits only that
folder; with ``auto_push`` it also pushes. With any other mode it does nothing
and succeeds. This is the only place the CLI runs an external program: ``git``,
with an argument list and a timeout, never through a shell.

With ``--job`` a checkpoint takes only what its own job may take (SPEC 5.1): the
folder of every other open job and the folder of an agent whose draft another
open job holds are left for that job's own checkpoint and reported as
``held_back``. Files are named one by one, so what is committed is exactly the
answer's ``files``.

API: :func:`run`, :func:`git`, :func:`held_paths`.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from .errors import AFError, Refused
from .util import posix

GIT_TIMEOUT = 60


def git(args: list[str], cwd: Path, timeout: int = GIT_TIMEOUT, stdin: str | None = None
        ) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, env=env, input=stdin,
                              stdin=None if stdin is not None else subprocess.DEVNULL)
    except FileNotFoundError as exc:
        raise Refused("git is not installed or not on PATH.", fix="Install git, or set backup.mode to another value.") from exc
    except subprocess.TimeoutExpired as exc:
        raise AFError(f"git {args[0]} did not finish within {timeout} seconds.") from exc


def held_paths(store: Any, job_id: str) -> list[tuple[str, str]]:
    """``(client-relative folder, other job id)``: what another open job keeps for its own checkpoint.

    The folder of every other open job, and the folder of the agent whose draft another open job holds
    (SPEC 6.2 rule 8): prompts, fixtures and scenarios edited there are not approved yet.
    """
    from .jobs import TERMINAL, holds_draft

    out: list[tuple[str, str]] = []
    for other in store.all_jobs():
        if other.get("id") == job_id or other.get("status") in TERMINAL:
            continue
        out.append((f"jobs/{other['id']}", other["id"]))
        if other.get("agent") and holds_draft(store.flows, other):
            out.append((f"agents/{other['agent']}", other["id"]))
    return out


def _changed_files(ws_root: Path, path: str) -> list[str]:
    """Workspace-relative files under ``path`` that changed or are new (renames count both names)."""
    status = git(["status", "--porcelain=v1", "-z", "-uall", "--", path], ws_root)
    if status.returncode != 0:
        raise AFError(f"git status failed: {status.stderr.strip()}")
    # Porcelain paths are relative to the repository root, whatever the folder git ran in: when the workspace is
    # a subfolder of the repository, take that prefix off so the names are relative to the workspace.
    prefix = git(["rev-parse", "--show-prefix"], ws_root).stdout.strip()
    entries = [e for e in status.stdout.split("\0") if e]
    files: list[str] = []
    skip = False
    for entry in entries:
        if skip:  # the old name of a rename: the new one came first
            skip = False
            name = entry
        else:
            code, name = entry[:2], entry[3:]
            skip = code[0] in "RC" or code[1] in "RC"
        files.append(name[len(prefix):] if prefix and name.startswith(prefix) else name)
    return sorted(set(files))


def run(client: Any, job_id: str | None = None, store: Any = None, also: list[str] | None = None) -> dict[str, Any]:
    from .scan import personal_by_file, scan_client

    ws = client.ws
    backup = ws.backup
    mode = backup.get("mode", "none")
    if mode != "git" or not backup.get("auto_commit", False):
        return {"ok": True, "skipped": True, "mode": mode,
                "reason": "backup.mode is not git" if mode != "git" else "auto_commit is off"}
    scan = scan_client(client.dir)
    if scan["secrets"]:
        raise Refused(f"The client folder holds {len(scan['secrets'])} secret finding(s); nothing was committed.",
                      fix="Remove the secrets (run `agentfactory scan` for file and line), then checkpoint again.",
                      secrets=scan["secrets"])
    inside = git(["rev-parse", "--is-inside-work-tree"], ws.root)
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        raise Refused("The workspace is not a git repository.",
                      fix="Run `git init` in the workspace, or set backup.mode to synced-folder or none.")
    path = posix(client.dir.relative_to(ws.root))
    held = held_paths(store, job_id) if (store is not None and job_id) else []
    taken_also = {posix(Path(p)).strip("/") for p in also or []}
    for extra in taken_also:
        if extra.startswith("../") or extra == ".." or Path(extra).is_absolute():
            raise Refused(f"--also {extra} is outside the client folder.", fix="Name the file relative to the client folder.")
    files: list[str] = []
    held_back: dict[tuple[str, str], int] = {}
    for name in _changed_files(ws.root, path):
        relative = name[len(path) + 1:] if name.startswith(path + "/") else name
        owner = next(((folder, other) for folder, other in held
                      if (relative == folder or relative.startswith(folder + "/")) and relative not in taken_also), None)
        if owner:
            held_back[owner] = held_back.get(owner, 0) + 1
        else:
            files.append(name)
    result: dict[str, Any] = {"ok": True, "skipped": False, "mode": mode, "path": path, "committed": False,
                              "pushed": False, "personal_warnings": len(scan["personal"]),
                              "personal_files": personal_by_file(scan["personal"]), "files": files,
                              "held_back": [{"path": folder, "job": other, "files": count}
                                            for (folder, other), count in sorted(held_back.items())]}
    if not files:
        result["reason"] = "nothing to commit"
        return result
    specs = "\0".join(f":(literal){name}" for name in files) + "\0"
    added = git(["add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul"], ws.root, stdin=specs)
    if added.returncode != 0:
        raise AFError(f"git add failed: {added.stderr.strip()}")
    message = f"agentfactory: checkpoint {client.slug}" + (f" ({job_id})" if job_id else "")
    commit = git(["commit", "-m", message, "--pathspec-from-file=-", "--pathspec-file-nul"], ws.root, stdin=specs)
    if commit.returncode != 0:
        raise AFError(f"git commit failed: {commit.stderr.strip() or commit.stdout.strip()}")
    head = git(["rev-parse", "HEAD"], ws.root)
    result.update(committed=True, commit=head.stdout.strip(), message=message)
    if backup.get("auto_push"):
        push = git(["push"], ws.root, timeout=120)
        result["pushed"] = push.returncode == 0
        if push.returncode != 0:
            result["push_error"] = push.stderr.strip()[:500]
    return result


def register(sub: Any, common: Any) -> None:
    from .runtime import leaf

    p = leaf(sub, "checkpoint", "Commit the client folder when backup.mode is git.", common)
    p.add_argument("--job", help="Take only what this job may take; another open job's files stay for its own.")
    p.add_argument("--also", action="append", default=[], metavar="PATH",
                   help="A client-relative file held by another job that this job changed on purpose (repeatable).")
    p.set_defaults(handler=_h_checkpoint)


def _h_checkpoint(ctx: Any) -> tuple[Any, int, str]:
    job_id = store = None
    if ctx.args.job:
        from .jobs import JobStore

        store = JobStore(ctx.client, ctx.flows)
        job_id = store.resolve_id(ctx.args.job)
    result = run(ctx.client, job_id, store=store, also=list(ctx.args.also or []))
    if result.get("skipped"):
        return result, 0, f"Checkpoint skipped: {result['reason']}."
    message = "Checkpoint committed." if result["committed"] else "Checkpoint: nothing to commit."
    if result.get("held_back"):
        message += " Held back for other jobs: " + ", ".join(
            f"{h['path']} ({h['job']})" for h in result["held_back"]) + "."
    return result, 0, message
