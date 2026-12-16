# CLAUDE.md

Instructions for Claude Code when working in this repository.

## Project

Zabbix MCP server — 175 tools across 40+ modules. Python 3.10+, FastMCP framework, async httpx HTTP/2 client. Zabbix 6.2–8.0.

## Commands

```bash
uv run pytest                              # run all tests (~2,600 tests, ~15s)
uv run pytest tests/test_registration.py   # tool registration only
uv run pytest tests/test_server.py         # JSON-RPC subprocess test
uv run pytest -k "test_name"               # single test by name
uv run zbbx-mcp run <tool> key=value       # call one tool headless (ADR 163)
```

## Architecture

### Core modules

| File | Purpose |
|------|---------|
| `server.py` | Entry point, `create_server()` factory, response compression |
| `headless.py` | `zbbx-mcp tools` / `zbbx-mcp run <tool>`: one call through the real server in-process, schema-typed args, `--json`, exit codes 0/1/2, written files from the output gate (ADR 163) |
| `client.py` | `ZabbixClient` — async httpx HTTP/2, JSON-RPC, rollback log |
| `config.py` | Env var loading, multi-instance config |
| `data.py` | Shared data fetching, `ServerRow`, `extract_country()`, constants, region maps |
| `fetch.py` | Shared fetch helpers (`fetch_traffic_map`, `fetch_cpu_map`, `fetch_enabled_hosts`) |
| `classify.py` | Host classification + provider detection. Table loaded from `data/provider_cidrs.json` (generated — see `scripts/gen_provider_cidrs.py`); override with `ZABBIX_PROVIDER_CIDRS`. No tools/ imports |
| `app_map.py` | The product's catalogue as a map the tool is given (`ZABBIX_APP_MAP`): dataclasses, fail-closed loader, age vs predicate window, IP join over every interface. No tools/ imports (ADR 143) |
| `api_compat.py` | What differs across Zabbix 6.2–8.0: removed methods (guard-enforced), value/item/media type maps, acknowledge-action labels, table-safe text. Never request a newer-only field. No tools/ imports (ADR 162) |
| `config_cache.py` | Short-lived cache + single-flight for configuration reads (never values); cleared by any write through the client (ADR 166) |
| `trends.py` | `fetch_trends` — the one fleet-scale `trend.get`: row-budgeted chunks, bounded concurrency, window-sized limits; guard-enforced (ADR 160) |
| `rollback.py` | Pre-mutation snapshots, `SNAPSHOT_CONFIG` |
| `excel.py` | Shared Excel formatting (bandwidth thresholds, color fills) |
| `formatters.py` | Output formatters (severity labels, host/trigger formatting) |
| `logging.py` | JSON structured logging + Sentry integration |

### Tool modules (43 files in `tools/`)

| Module | Tools | Purpose |
|--------|-------|---------|
| `hosts.py` | 7 | `search_hosts`, `get_host`, CRUD, `get_server_clusters`, `search_hosts_by_location` |
| `problems.py` | 6 | `get_problems`, `get_problem_detail`, `get_problem_age_buckets`, `acknowledge_problem`, `bulk_acknowledge`, `rank_problem_cause` |
| `hostgroups.py` | 3 | CRUD for host groups |
| `triggers.py` | 4 | CRUD for triggers |
| `templates.py` | 3 | `get_templates`, link/unlink |
| `items.py` | 7 | `get_host_items`, `search_items`, CRUD, `get_item_history`, `get_graphs` |
| `events.py` | 6 | `get_events`, `get_trends`, `get_event_frequency`, `get_correlated_events` |
| `dashboards.py` | 3 | `get_dashboards`, `get_dashboard_detail`, `find_host_dashboard` |
| `maintenance.py` | 3 | CRUD for maintenance windows |
| `discovery.py` | 1 | `get_discovery_rules` |
| `configuration.py` | 2 | `export_configuration`, `import_configuration` |
| `scripts.py` | 2 | `get_scripts`, `execute_script` |
| `services.py` | 2 | `get_services`, `get_sla` |
| `macros.py` | 6 | Host/global macros, `set_bulk_macro` |
| `rollback_tools.py` | 3 | `get_rollback_history`, `rollback_last`, `rollback_by_index` |
| `inventory_map.py` | 3 | `get_server_map`, `get_product_summary`, `get_provider_summary` |
| `inventory_load.py` | 8 | `get_server_load`, `get_high_cpu_servers`, `get_underloaded_servers`, `get_unknown_providers`, `identify_providers` |
| `alerts.py` | 2 | `get_alerts`, `get_alert_summary` |
| `users.py` | 1 | `get_users` |
| `dead_protocols.py` | 1 | `detect_dead_protocols` — a protocol dead behind an UP-if-any host; groups by CHECK so a fleet-wide outage reads as one row |
| `tokens.py` | 1 | `get_api_tokens` — expiry / last-use / owner audit; ranks by risk, never renders a denied `token.get` as an empty list |
| `proxies.py` | 1 | `get_proxies` |
| `maps.py` | 2 | `get_maps`, `get_map_detail` |
| `media.py` | 2 | `get_media_types`, `get_actions` |
| `slack.py` | 2 | `send_slack_message`, `send_slack_report` |
| `costs.py` | 4 | `import_server_costs`, `set_bulk_cost`, `import_costs_by_ip`, `get_cost_summary` |
| `traffic.py` | 5 | `detect_traffic_anomalies`, `detect_traffic_drops`, `get_traffic_report`, `detect_regional_anomalies`, `get_traffic_drop_timeline` |
| `traffic_erosion.py` | 1 | `detect_traffic_erosion` — multi-week cohort-relative slow-decline detector (the acute `detect_traffic_drops` blind spot) |
| `traffic_totals.py` | 1 | `get_traffic_totals` — one total for a fleet slice, carrier NIC per host, uncovered hosts named rather than summed as zero |
| `traffic_shaping.py` | 1 | `detect_traffic_shaping` — flat-ceiling signature: separates a rate limit from lost demand (hourly `value_max`, not avg) |
| `trends_health.py` | 3 | `get_health_assessment`, `get_shutdown_candidates`, `get_capacity_planning` |
| `trends_compare.py` | 3 | `get_trends_batch`, `get_server_dashboard`, `compare_servers` |
| `geo_traffic.py` | 4 | `detect_regional_anomalies`, `get_geo_traffic_trends`, `get_expansion_report`, `get_regional_density_map` |
| `geo_inventory.py` | 1 | `get_geo_inventory` — a country's fleet by resolved DATACENTER, not hostname code; Free/Paid split, mislabelled-out and unresolved hosts named |
| `app_view.py` | 1 | `get_app_view` — what the client app offers per audience / section / entry, joined to Zabbix by member IP; unmatched members named, agents not reporting named, stale map flagged (ADR 143) |
| `geo_health.py` | 6 | `get_service_uptime_report`, `get_service_health_matrix`, `get_latency_estimate`, `get_servers_by_ping` |
| `health.py` | 4 | `check_connection`, `get_active_problems`, `get_agent_unreachable`, `get_error_rate` |
| `availability.py` | 2 | `get_host_availability`, `get_recent_changes` |
| `analysis.py` | 3 | `get_incident_report`, `correlate_logs`, `analyze_server_roles` |
| `audit.py` | 1 | `get_audit_log` |
| `domains.py` | 3 | `get_domain_list`, `get_domain_status`, `get_ssl_expiry` |
| `web_scenarios.py` | 2 | `get_web_scenarios`, `get_web_scenario_status` |
| `executive.py` | 7 | `get_executive_dashboard`, `get_month_over_month`, `get_fleet_risk_score`, `get_sla_dashboard`, `get_report_snapshot`, `get_peak_analysis`, `get_product_audit` |
| `predictive.py` | 1 | `get_predictive_alerts` — regress a metric's trend to a threshold crossing (split from `executive.py`, ADR 097) |
| `ceo_report.py` | 1 | `generate_ceo_report` — full HTML report with all analytics |
| `report.py` | 1 | `generate_server_report` (Excel) |
| `infra_report.py` | 1 | `generate_infra_report` (Excel) |
| `full_report.py` | 1 | `generate_full_report` (Excel, 8 sheets) |
| `html_report.py` | 1 | `generate_html_report` (HTML, dark theme) |
| `dashboard_report.py` | 2 | `export_dashboard`, `classify_external_ips` |
| `check_flaps.py` | 1 | `detect_check_flaps` — minute-level flap matrix: prober-noise subtraction, TEST-check split, chronic-but-triggerless ranking |
| `bootstrap.py` | 2 | `build_provider_overrides`, `build_datacenter_overrides` — draft the deployment-specific range files ADR 120/122 expect, named from reverse DNS; write a draft for review, never the live file |
| `crosscheck.py` | 1 | `compare_report_facts` — diff a sibling reporting pipeline's published facts against live Zabbix; judges only provably-identical definitions (ADR 101) |
| `ansible_reconcile.py` | 1 | `reconcile_ansible_inventory` — Ansible inventories (`ansible-inventory --list` JSON or INI) vs monitored hosts: unmonitored, unmanaged by product, IP drift; read-only (ADR 169) |
| `triage.py` | 1 | `triage_slack_alert` — resolve an alert line's host, re-query live Zabbix, verdict (read-only); pure core in `alert_triage.py`; traffic-drop alerts judged by `traffic_verdict.py` (ADR 152) |

### Environment variables

| Variable | Purpose |
|----------|---------|
| `ZABBIX_URL` / `ZABBIX_TOKEN` | Required: Zabbix connection |
| `ZABBIX_SERVICE_CHECK_KEY` | Primary service health check item key |
| `ZABBIX_SERVICE2_CHECK_KEY` | Secondary service check key |
| `ZABBIX_SERVICE3_CHECK_KEY` | Tertiary service check key |
| `ZABBIX_CONNECTIONS_KEY` | Connection count item key |
| `ZABBIX_BILLING_RENAMES` | Billing name translations (`old1:new1,old2:new2`) |
| `ZABBIX_PRODUCT_MAP` | JSON file mapping host groups to products |
| `ZABBIX_TEMPLATE_PRODUCT_MAP` | Template → product-group allow-list (`{"tpl":"group"}` or `tpl:group,…`); rescues hosts a mixed group left non-serving. Unset = disabled, ADR 115 |
| `ZABBIX_HIDE_PRODUCTS` | Comma-separated products to hide from reports |
| `ZABBIX_TRAFFIC_UNIT` | Set `bytes` if net.if.in returns bytes/sec (default: bits/sec) |
| `ZABBIX_COMPACT` / `ZABBIX_COMPACT_TOOLS` | Token optimization |
| `ZABBIX_RESPONSE_BUDGET` | Max chars per response (default: 6000) |
| `ZABBIX_CONFIG_CACHE_TTL` | Seconds configuration reads (NIC discovery) stay cached; default 300, `0` off; writes clear it — ADR 166 |
| `ZABBIX_TREND_CONCURRENCY` | Trend requests in flight, 1–16, default 4 — ADR 166 |
| `ZABBIX_READ_ONLY` | Disable write operations |
| `ZABBIX_ALLOWED_HOSTS` | Extra Host headers the HTTP transports accept (DNS-rebinding guard, always on) — ADR 170 |
| `ZABBIX_PROVIDER_CIDRS` | Provider → CIDR map (inline JSON or a file path) searched before the generated table, most-specific-first. **This is where accurate detection comes from** — the built-in table resolves little of any specific deployment. Draft one with the `build_provider_overrides` tool. Unset = generated table only, ADR 120 |
| `ZABBIX_DATACENTER_CIDRS` | Datacenter ranges as `{"Provider": [["cidr", "City, CC"], …]}` (inline JSON or a file path), most-specific-first. **The built-in table is empty** — unset means no city is reported. Draft one with the `build_datacenter_overrides` tool, ADR 122 |
| `ZABBIX_APP_MAP` | The product's catalogue (inline JSON or a file path) written by a private exporter — audiences → sections → entries → members by IP. Read per call, fail-closed; unset = `get_app_view` says so, ADR 143 |
| `ZABBIX_TRAFFIC_DROP_PATTERN` | Regex naming the traffic-drop trigger class for `triage_slack_alert`; that class is judged from the carrier interface, not the problem table. Unset = a generic default, ADR 152 |
| `ZBBX_SENSITIVE_STRINGS` | Optional deny-list (file path or inline `a,b,c`) of identifiers that must not appear in fixtures. Enforced by the fixture guard when set; skipped loudly when unset — ADR 119 |

## Adding a new tool

1. Add `@mcp.tool()` async function inside `register()` in the appropriate `tools/*.py` file
2. Gate with `if "tool_name" not in skip:`
3. If the tool mutates data, add it to `WRITE_TOOLS` in `tools/__init__.py`
4. Add the tool name to `EXPECTED_TOOLS` in `tests/test_registration.py`
5. Update the tool count assertion in `tests/test_server.py`
6. Update the README counts (badge, headline, tier table) and the CLAUDE.md
   header — `tests/test_guards.py` pins them to the computed registry
7. If the tool calls the Zabbix API, prefer a wire-contract test using
   `tests/wiretest.py` (`RecordingClient` + `run_tool`) — pure-core tests
   alone shipped two live -32602 bugs (ADR 068/070); `test_guards.py`
   also AST-checks known-invalid params (e.g. `selectHosts` on `problem.get`)
8. Run `uv run pytest` — all tests must pass

## Rules

- **Never commit `tasks.md`** — it's in `.gitignore`
- **No sensitive data in code or git** — no real hostnames, company names, product names, protocol names, or server naming patterns
- **No hardcoded service identifiers** — all service check keys configurable via env vars
- **Country filter** — always use `extract_country(hostname)` for exact 2-letter match
- **Compact by default** — use `max_results` with sensible defaults, group repetitive entries
- **Error handling** — catch `(httpx.HTTPError, ValueError)`, return user-friendly string
- **Token budget** — responses truncated by `ZABBIX_RESPONSE_BUDGET`. Design output to fit
- **Imports** — `classify.py` must not import from `tools/` (circular import risk)
- **File budgets** — src ≤ 1100 lines, tests ≤ 1000 lines (enforced by
  `tests/test_guards.py`). When a file approaches the budget, start a new
  domain module instead of appending — no grandfathered exceptions

## Branching

- `dev` — active development branch
- `main` — stable, always fast-forward merged from `dev`
- Always confirm before `git push`

## `/mcp` version label

The `/mcp` dialog labels servers by their **config key** in
`~/.claude.json`, not by `serverInfo.name`. After a version bump, run
`python3 scripts/sync-mcp-label.py` to re-key the entry to
`zabbix v<version>`, then reconnect `/mcp`. Check the running build any
time with `uv run zbbx-mcp --version`. See ADR 061.
