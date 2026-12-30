# 171. Remove orjson

## Status

Accepted (v1.20.2). Replaces the parser choice in ADR 166.

## Context

Four advisories cover every orjson release this project could install, up to
and including 3.13.0, the newest one:

| CVE | Severity | Function | Reached here |
|---|---|---|---|
| CVE-2026-120506 | critical | `dumps` | no |
| CVE-2026-111186 | high | `dumps` | no |
| CVE-2026-111182 | high | `loads` | yes |
| CVE-2026-111189 | medium | `loads` of a released `memoryview` | no, `bytes` only |

CVE-2026-111182 lets a crafted object key collide with a cached one, so a
value lands under the wrong field. Every Zabbix response went through that
function.

ADR 149 answers an advisory with a version floor. There is no fixed release
to set a floor at.

## Decision

- Remove orjson from the dependencies and the lock.
- Parse responses with the standard library `json`, unconditionally. An
  optional import would still pick up a vulnerable copy that another package
  installed in the same environment.
- Another fast parser is not added: ADR 166 measured the time of heavy tools
  as mostly the server's.

## Consequences

- No open advisory remains on the locked dependencies.
- Parsing very large responses is slower; the caching and lean reads of
  ADR 166 are unaffected.
- `tests/test_no_orjson.py` fails if the package returns to the dependencies,
  the lock or the source. Adopting a fixed release later is a new decision.
