"""``checkpoint``: the backup commit of a client folder (SPEC section 5.1).

With ``backup.mode: git`` and ``auto_commit``, it scans the client folder first
(refusing, exit 2, while a secret finding exists), then commits only that
folder; with ``auto_push`` it also pushes. With any other mode it does nothing
and succeeds. This is the only place the CLI runs an external program: ``git``,
with an argument list and a timeout, never through a shell.

API: :func:`run`, :func:`git`.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from .errors import AFError, Refused
from .util import posix

GIT_TIMEOUT = 60


def git(args: list[str], cwd: Path, timeout: int = GIT_TIMEOUT) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, env=env, stdin=subprocess.DEVNULL)
    except FileNotFoundError as exc:
        raise Refused("git is not installed or not on PATH.", fix="Install git, or set backup.mode to another value.") from exc
    except subprocess.TimeoutExpired as exc:
        raise AFError(f"git {args[0]} did not finish within {timeout} seconds.") from exc


def run(client: Any, job_id: str | None = None) -> dict[str, Any]:
    from .scan import scan_client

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
    added = git(["add", "-A", "--", path], ws.root)
    if added.returncode != 0:
        raise AFError(f"git add failed: {added.stderr.strip()}")
    staged = git(["diff", "--cached", "--quiet", "--", path], ws.root)
    result: dict[str, Any] = {"ok": True, "skipped": False, "mode": mode, "path": path, "committed": False,
                              "pushed": False, "personal_warnings": len(scan["personal"])}
    if staged.returncode == 0:
        result["reason"] = "nothing to commit"
        return result
    message = f"agentfactory: checkpoint {client.slug}" + (f" ({job_id})" if job_id else "")
    commit = git(["commit", "-m", message, "--", path], ws.root)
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
    p.add_argument("--job")
    p.set_defaults(handler=_h_checkpoint)


def _h_checkpoint(ctx: Any) -> tuple[Any, int, str]:
    job_id = None
    if ctx.args.job:
        from .jobs import JobStore

        store = JobStore(ctx.client, ctx.flows)
        job_id = store.resolve_id(ctx.args.job)
    result = run(ctx.client, job_id)
    if result.get("skipped"):
        return result, 0, f"Checkpoint skipped: {result['reason']}."
    return result, 0, "Checkpoint committed." if result["committed"] else "Checkpoint: nothing to commit."
