# 169. Reconcile Ansible inventories with monitored hosts

## Status

Accepted

## Context

A host register (what exists, which product, which group) is only useful
while it matches reality. The two sources most deployments already have are
the Ansible inventories (what is managed) and Zabbix (what is monitored).
Nothing compared them, so hosts could be managed but unmonitored, monitored
but unmanaged, or carry a different address in each.

A register kept by hand drifts within weeks. A diff that runs every night
does not.

## Decision

- **One read-only tool, `reconcile_ansible_inventory`.** It takes one or
  more inventory files and reports three lists:
  - hosts only in Ansible (managed, not monitored), with their groups;
  - hosts only in Zabbix (monitored, in none of the given inventories),
    grouped by product;
  - hosts whose `ansible_host` IP is on none of the matched Zabbix host's
    interfaces.
- **Ansible parses Ansible.** The input is the JSON that
  `ansible-inventory -i <inventory> --list` prints, so YAML, directories,
  ranges, children and dynamic inventories are resolved by Ansible itself.
  Plain INI is also read directly for the simple case. No YAML dependency
  and no second inventory parser.
- **Matching never guesses.** In order: exact technical or visible name;
  `ansible_host` (or a name that is an IP) against interface IPs, loopback
  excluded; the short name before the first dot, only when exactly one
  Zabbix host has it. An ambiguous short name stays unmatched, because a
  wrong pairing would hide the host the check exists to find.
- **A DNS `ansible_host` is not judged** for IP drift; only literal IPs are
  compared.
- `inventory_text` takes the same content inline, for an HTTP deployment
  whose server cannot see the client's files. Paths are confined to the
  allowed roots (ADR 076). The tool is in the
  `ops` tier and runs headless (ADR 163) for a nightly job.

## Consequences

- A nightly `zbbx-mcp run reconcile_ansible_inventory inventory_paths=…`
  turns the register into a report; `MATCH` is the exit criterion.
- Hosts only in Zabbix include hosts no inventory is meant to cover
  (monitoring, appliances). Grouping by product keeps those visible as one
  row each rather than a long list.
