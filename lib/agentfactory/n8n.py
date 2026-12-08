"""``n8n bind|probe|status``: connector instances in ``agentfactory.json`` (SPEC 5.1, 9.2).

The CLI never calls n8n. ``probe`` reads the newest fresh ``search_workflows``
and ``list_credentials`` captures of the instance and records what they show:
credential **types** only, never names, ids or data.

API: :func:`bind`, :func:`probe`, :func:`status`, :func:`credential_types_from`,
:func:`probe_age_hours`.
"""

from __future__ import annotations

import datetime as _dt
import re
from typing import Any

from . import captures
from .errors import Refused, UsageError
from .util import iso, parse_iso, utc_now, utc_now_iso

PREFIX_RE = re.compile(r"^mcp__.+?__$")
LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


def bind(ws: Any, label: str, prefix: str) -> dict[str, Any]:
    if not label or not LABEL_RE.match(label):
        raise UsageError(f"Invalid instance label {label!r}.")
    if not prefix or not PREFIX_RE.match(prefix) or prefix.count("__") != 2:
        raise UsageError(f"Invalid tool prefix {prefix!r}: it is the tool-name prefix up to and including the second '__' "
                         "(for example mcp__<server>__).")
    instances = ws.config.setdefault("instances", {})
    for other, entry in instances.items():
        if other != label and isinstance(entry, dict) and entry.get("connector_prefix") == prefix:
            raise Refused(f"Prefix {prefix} is already bound to instance {other!r}.",
                          fix="One connector belongs to one instance.")
    entry = instances.get(label) if isinstance(instances.get(label), dict) else {}
    entry = {"connector_prefix": prefix, "probed_at": entry.get("probed_at"), "version": entry.get("version"),
             "plan": entry.get("plan"), "credential_types": entry.get("credential_types") or []}
    instances[label] = entry
    ws.save_config()
    return {"ok": True, "instance": label, **entry}


def credential_types_from(response: Any) -> list[str]:
    """Credential types in a ``list_credentials`` response (shape not observed: read defensively)."""
    items: list[Any] = []
    if isinstance(response, list):
        items = response
    elif isinstance(response, dict):
        for field in ("data", "credentials", "items", "results"):
            if isinstance(response.get(field), list):
                items = response[field]
                break
    types = set()
    for item in items:
        if isinstance(item, dict):
            value = item.get("type") or item.get("credentialType")
            if isinstance(value, str) and value:
                types.add(value)
    return sorted(types)


def _instance_capture(ws: Any, tool: str, label: str, prefix: str) -> captures.CaptureRef | None:
    def mine(ref: captures.CaptureRef) -> bool:
        data = ref.data
        return data.get("instance") == label or (data.get("instance") is None and data.get("connector_prefix") == prefix)

    return captures.newest(ws, tool=tool, where=mine)


def probe(ws: Any, label: str, version: str | None = None, plan: str | None = None,
          now: _dt.datetime | None = None) -> dict[str, Any]:
    entry = ws.instances().get(label)
    if not isinstance(entry, dict):
        raise UsageError(f"No instance {label!r} is bound.", fix=f"Run `agentfactory n8n bind --instance {label} --tool-prefix <prefix>`.")
    prefix = entry.get("connector_prefix")
    now = now or utc_now()
    found: dict[str, captures.CaptureRef] = {}
    missing = []
    for tool in ("search_workflows", "list_credentials"):
        ref = _instance_capture(ws, tool, label, prefix)
        if ref is None or not ref.ok or not captures.is_fresh(ref, now):
            missing.append(tool)
        else:
            found[tool] = ref
    if missing:
        raise Refused("No fresh successful capture of: " + ", ".join(missing) + ".",
                      fix="Make the probe calls through the connector (search_workflows with a small limit, list_credentials), then run probe again.",
                      missing=missing)
    types = credential_types_from(found["list_credentials"].response)
    listed = (found["search_workflows"].response or {}).get("data") if isinstance(found["search_workflows"].response, dict) else []
    listed = [w for w in listed or [] if isinstance(w, dict)]
    entry["credential_types"] = types
    entry["probed_at"] = iso(min(ref.at for ref in found.values()))
    if version is not None:
        entry["version"] = version
    if plan is not None:
        entry["plan"] = plan
    ws.save_config()
    return {"ok": True, "instance": label, "probed_at": entry["probed_at"], "credential_types": types,
            "version": entry.get("version"), "plan": entry.get("plan"),
            "workflows_listed": len(listed),
            "not_available_in_mcp": sorted(str(w.get("id")) for w in listed if w.get("availableInMCP") is False),
            "captures": {tool: ref.rel for tool, ref in found.items()}}


def probe_age_hours(entry: dict[str, Any] | None, now: _dt.datetime | None = None) -> float | None:
    at = parse_iso((entry or {}).get("probed_at"))
    if at is None:
        return None
    return round(((now or utc_now()) - at).total_seconds() / 3600, 2)


def status(ws: Any) -> dict[str, Any]:
    from .workspace import Client

    users: dict[str, list[str]] = {}
    for slug in ws.client_slugs():
        try:
            label = Client(ws, slug).instance_label
        except Exception:  # noqa: BLE001 - a broken project.json must not hide the rest
            label = None
        if label:
            users.setdefault(label, []).append(slug)
    out = []
    for label, entry in ws.instances().items():
        entry = entry if isinstance(entry, dict) else {}
        out.append({"instance": label, "connector_prefix": entry.get("connector_prefix"),
                    "probed_at": entry.get("probed_at"), "probe_age_hours": probe_age_hours(entry),
                    "version": entry.get("version"), "plan": entry.get("plan"),
                    "credential_types": entry.get("credential_types") or [], "clients": users.get(label, [])})
    return {"bound": bool(out), "instances": out, "at": utc_now_iso()}


def register(sub: Any, common: Any) -> None:
    from .runtime import group, leaf

    g = group(sub, "n8n", "Connector instances.", common)
    p = leaf(g, "bind", "Bind a connector (its tool-name prefix) to an instance label.", common)
    p.add_argument("--instance", required=True)
    p.add_argument("--tool-prefix", required=True)
    p.set_defaults(handler=lambda c: _done(bind(c.workspace, c.args.instance, c.args.tool_prefix),
                                           f"Instance {c.args.instance} bound to {c.args.tool_prefix}."))
    p = leaf(g, "probe", "Refresh instance facts from the newest search_workflows and list_credentials captures.", common)
    p.add_argument("--instance", required=True)
    p.add_argument("--version")
    p.add_argument("--plan")
    p.set_defaults(handler=lambda c: _done(probe(c.workspace, c.args.instance, c.args.version, c.args.plan),
                                           f"Instance {c.args.instance} probed."))
    p = leaf(g, "status", "Show bound instances.", common)
    p.set_defaults(handler=lambda c: _done(status(c.workspace), ""))


def _done(result: dict[str, Any], message: str) -> tuple[Any, int, str]:
    return result, 0, message
