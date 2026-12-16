"""Reconcile Ansible inventories with the hosts Zabbix monitors (ADR 169).

A host register only stays true if something compares it with reality. The
two sources that already exist are the Ansible inventories (what is managed)
and Zabbix (what is monitored); this tool is the diff between them, so the
register is a report that can run every night instead of a table that rots.

Input is either the JSON that ``ansible-inventory -i <inventory> --list``
prints or a plain INI inventory. The JSON route lets Ansible itself resolve
YAML, directories, ``[01:20]`` ranges, children and dynamic inventories, so
this module does not grow a second inventory parser and needs no YAML library.

Matching, in order: the inventory name equals the Zabbix technical or visible
name; the ``ansible_host`` (or a name that is an IP) equals an interface IP;
the short name (before the first dot) equals exactly one Zabbix host's short
name. An ambiguous short name never matches, so a wrong pairing cannot hide a
host that is really missing.
"""

from __future__ import annotations

import ipaddress
import json
import re
import shlex

import httpx

from zbbx_mcp.classify import classify_host
from zbbx_mcp.data import fetch_enabled_hosts
from zbbx_mcp.resolver import InstanceResolver
from zbbx_mcp.utils import confined_input_path

_RANGE = re.compile(r"\[(\d+):(\d+)\]")
_HOST_PORT = re.compile(r"([^:\s]+):(\d+)")
_MAX_EXPANSION = 10_000
_IGNORED_IPS = frozenset({"", "127.0.0.1", "0.0.0.0", "::1"})


def _norm_ip(value: str) -> str:
    """Canonical IP text (IPv6 compressed, lower case), or "" if not an IP."""
    try:
        return ipaddress.ip_address(value).compressed
    except ValueError:
        return ""


def _expand(name: str) -> list[str]:
    """Expand Ansible numeric ranges: ``node[01:03]`` -> node01..node03."""
    m = _RANGE.search(name)
    if not m:
        return [name]
    total = 1
    for a, b in _RANGE.findall(name):
        if int(b) < int(a):
            raise ValueError(f"unsupported host range in {name!r}")
        total *= int(b) - int(a) + 1
    if total > _MAX_EXPANSION:
        raise ValueError(f"host range in {name!r} expands to more than {_MAX_EXPANSION} hosts")
    start, end = m.group(1), m.group(2)
    lo, hi = int(start), int(end)
    width = len(start) if start.startswith("0") else 0
    out: list[str] = []
    for i in range(lo, hi + 1):
        out.extend(_expand(name[:m.start()] + str(i).zfill(width) + name[m.end():]))
    return out


def _add(hosts: dict, name: str, ip: str = "", group: str = "") -> None:
    h = hosts.setdefault(name, {"ip": "", "groups": set()})
    if ip and not h["ip"]:
        h["ip"] = ip
    if group:
        h["groups"].add(group)


def _parse_json(data) -> dict[str, dict]:
    if not isinstance(data, dict):
        raise ValueError("not `ansible-inventory --list` JSON")
    hosts: dict[str, dict] = {}
    meta = data.get("_meta")
    hostvars = meta.get("hostvars") if isinstance(meta, dict) else None
    for name, hv in (hostvars if isinstance(hostvars, dict) else {}).items():
        ip = hv.get("ansible_host", "") if isinstance(hv, dict) else ""
        _add(hosts, str(name), str(ip or ""))
    for group, body in data.items():
        if group == "_meta" or not isinstance(body, dict):
            continue
        members = body.get("hosts")
        for name in members if isinstance(members, list) else []:
            _add(hosts, str(name), group=group)
    return hosts


def _parse_ini(text: str) -> dict[str, dict]:
    hosts: dict[str, dict] = {}
    group, collect = "ungrouped", True
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            group, _, kind = section.partition(":")
            collect = kind in ("", "hosts")  # :vars and :children hold no hosts
            continue
        if not collect:
            continue
        try:
            tokens = shlex.split(line, comments=True)
        except ValueError:
            tokens = line.split()
        if not tokens:
            continue
        hostvars = dict(t.split("=", 1) for t in tokens[1:] if "=" in t)
        pattern = tokens[0]
        port = _HOST_PORT.fullmatch(pattern)  # `host:2222`; IPv6 has several colons
        if port:
            pattern = port.group(1)
        for name in _expand(pattern):
            _add(hosts, name, hostvars.get("ansible_host", ""), group)
    return hosts


def parse_inventory(text: str) -> dict[str, dict]:
    """``{name: {"ip": str, "groups": set}}`` from ``--list`` JSON or INI."""
    stripped = text.lstrip()
    if stripped.startswith("{"):
        return _parse_json(json.loads(stripped))
    first = next((ln.strip() for ln in stripped.splitlines()
                  if ln.strip() and ln.strip()[0] not in "#;"), "")
    if first.startswith("---") or (first.endswith(":") and not first.startswith("[")):
        raise ValueError("this looks like a YAML inventory; pass the JSON from "
                         "`ansible-inventory -i <inventory> --list` instead")
    return _parse_ini(text)


def _zabbix_ips(host: dict) -> set[str]:
    ips = {_norm_ip(i.get("ip", "")) for i in host.get("interfaces", []) or []}
    return ips - _IGNORED_IPS


def _index(index: dict, key: str, host: dict) -> None:
    """Map key -> host; a key two different hosts share maps to None."""
    if index.get(key, host) is not host:
        index[key] = None
    else:
        index[key] = host


def reconcile(inventory: dict[str, dict], zhosts: list[dict]) -> dict:
    """Pair inventory hosts with Zabbix hosts; see the module docstring."""
    # Every index marks a key two hosts share as None: an ambiguous key
    # never matches, so a wrong pairing cannot hide a missing host.
    by_name: dict[str, dict | None] = {}
    by_short: dict[str, dict | None] = {}
    by_ip: dict[str, dict | None] = {}
    for h in zhosts:
        for n in {h.get("host", ""), h.get("name", "")} - {""}:
            _index(by_name, n.lower(), h)
            _index(by_short, n.lower().split(".")[0], h)
        for ip in _zabbix_ips(h):
            _index(by_ip, ip, h)

    matched, ansible_only, ip_drift = [], [], []
    seen: set[str] = set()
    for name, a in sorted(inventory.items()):
        key = name.lower()
        ip = _norm_ip(a["ip"]) or _norm_ip(name)
        z = (by_name.get(key) or (by_name.get(a["ip"].lower()) if a["ip"] else None)
             or (by_ip.get(ip) if ip else None) or by_short.get(key.split(".")[0]))
        if z is None:
            ansible_only.append((name, a))
            continue
        seen.add(z["hostid"])
        matched.append((name, z))
        zips = _zabbix_ips(z)
        if ip and zips and ip not in zips:
            ip_drift.append((name, ip, z.get("host", ""), sorted(zips)))
    zabbix_only = [h for h in zhosts if h["hostid"] not in seen]
    return {"matched": matched, "ansible_only": ansible_only,
            "zabbix_only": zabbix_only, "ip_drift": ip_drift,
            "zabbix_total": len(zhosts), "zabbix_matched": len(seen)}


def _capped(rows: list[str], limit: int) -> list[str]:
    if len(rows) <= limit:
        return rows
    return rows[:limit] + [f"_… and {len(rows) - limit} more_"]


def render(result: dict, inventory_count: int, max_results: int) -> str:
    m, ao, zo, drift = (result["matched"], result["ansible_only"],
                        result["zabbix_only"], result["ip_drift"])
    verdict = "MATCH" if not (ao or zo or drift) else "DIFF"
    parts = [
        f"**Ansible ↔ Zabbix: {verdict}**",
        f"_{inventory_count} in Ansible, {result['zabbix_total']} in Zabbix: "
        f"{result['zabbix_matched']} matched ({len(m)} inventory entries), "
        f"{len(ao)} only in Ansible, {len(zo)} only in "
        f"Zabbix, {len(drift)} with a different IP_",
    ]
    if ao:
        parts += ["\n### Only in Ansible (managed, not monitored)",
                  "| Host | ansible_host | Groups |", "|---|---|---|"]
        parts += _capped([f"| {n} | {a['ip'] or '–'} | {', '.join(sorted(a['groups'])) or '–'} |"
                          for n, a in ao], max_results)
    if drift:
        parts += ["\n### Different IP", "| Ansible host | ansible_host | Zabbix host | Zabbix IPs |",
                  "|---|---|---|---|"]
        parts += _capped([f"| {n} | {ip} | {zh} | {', '.join(zips)} |" for n, ip, zh, zips in drift],
                         max_results)
    if zo:
        by_product: dict[str, list[str]] = {}
        for h in zo:
            product, _ = classify_host(h.get("groups", []) or [])
            by_product.setdefault(product or "Unknown", []).append(h.get("host", ""))
        parts += ["\n### Only in Zabbix (monitored, not in these inventories)",
                  "| Product | Hosts | Examples |", "|---|---:|---|"]
        parts += _capped([f"| {p} | {len(ns)} | {', '.join(sorted(ns)[:5])} |"
                          for p, ns in sorted(by_product.items(), key=lambda kv: -len(kv[1]))],
                         max_results)
    return "\n".join(parts)


def register(mcp, resolver: InstanceResolver, skip: set[str] = frozenset()) -> None:

    if "reconcile_ansible_inventory" not in skip:

        @mcp.tool()
        async def reconcile_ansible_inventory(
            inventory_paths: str = "",
            inventory_text: str = "",
            max_results: int = 50,
            instance: str = "",
        ) -> str:
            """Diff Ansible inventories against the hosts Zabbix monitors.

            Lists hosts managed by Ansible but not monitored, hosts monitored
            but in none of the given inventories (by product), and hosts whose
            ansible_host differs from every Zabbix interface IP. Read-only;
            run it nightly (headless `zbbx-mcp run`) to keep a host register
            honest.

            Args:
                inventory_paths: Comma-separated inventory files. Each is the
                    JSON from `ansible-inventory -i <inv> --list` (any
                    inventory format, ranges and children resolved by Ansible)
                    or a plain INI inventory. Confined to the allowed roots.
                inventory_text: The same content passed inline, for a client
                    that cannot share files with the server (an HTTP
                    deployment). Merged with inventory_paths when both given.
                max_results: Rows per section (default: 50)
                instance: Zabbix instance (optional)
            """
            try:
                sources: list[tuple[str, str]] = []
                for path in [p.strip() for p in inventory_paths.split(",") if p.strip()]:
                    try:
                        with open(confined_input_path(path), encoding="utf-8") as fh:
                            sources.append((path, fh.read()))
                    except (ValueError, OSError) as e:
                        return f"Cannot read inventory {path!r}: {e}"
                if inventory_text.strip():
                    sources.append(("inventory_text", inventory_text))
                if not sources:
                    return "Pass inventory_paths or inventory_text."
                inventory: dict[str, dict] = {}
                for label, text in sources:
                    try:
                        parsed = parse_inventory(text)
                    except ValueError as e:
                        return f"Cannot read inventory {label!r}: {e}"
                    for name, a in parsed.items():
                        _add(inventory, name, a["ip"])
                        inventory[name]["groups"] |= a["groups"]
                if not inventory:
                    return "No hosts found in the given inventories."
                client = resolver.resolve(instance)
                zhosts = await fetch_enabled_hosts(client, extra_output=["name"])
                result = reconcile(inventory, zhosts)
                return render(result, len(inventory), max(1, int(max_results)))
            except (httpx.HTTPError, ValueError) as e:
                return f"Error: {e}"
