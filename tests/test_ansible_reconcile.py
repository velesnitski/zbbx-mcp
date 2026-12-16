"""Ansible inventory vs Zabbix host register (ADR 169).

The defining property: a host is reported missing only when it really is.
An ambiguous short name must never pair two different machines, because a
wrong match would hide the very host the register exists to find.
"""

import json

from tests.wiretest import RecordingClient, run_tool
from zbbx_mcp.tools import ansible_reconcile as mod
from zbbx_mcp.tools.ansible_reconcile import parse_inventory, reconcile

INI = """
# comment
lonely.example.net ansible_host=192.0.2.9

[edge]
node-aq[9001:9003].example.net
node-bv9001 ansible_host=192.0.2.21 ansible_user=ops

[edge:vars]
not_a_host=1

[all:children]
edge
"""

LIST_JSON = {
    "_meta": {"hostvars": {"node-aq9001": {"ansible_host": "192.0.2.11"},
                           "198.51.100.7": {}}},
    "all": {"children": ["ungrouped", "edge"]},
    "edge": {"hosts": ["node-aq9001", "198.51.100.7"]},
}


def _z(hostid, host, ips=(), name="", group="edge"):
    return {"hostid": hostid, "host": host, "name": name or host,
            "groups": [{"name": group}], "interfaces": [{"ip": i} for i in ips]}


class TestParse:
    def test_ini_hosts_ranges_vars_and_groups(self):
        inv = parse_inventory(INI)
        assert set(inv) == {"lonely.example.net", "node-aq9001.example.net",
                            "node-aq9002.example.net", "node-aq9003.example.net", "node-bv9001"}
        assert inv["lonely.example.net"] == {"ip": "192.0.2.9", "groups": {"ungrouped"}}
        assert inv["node-bv9001"]["ip"] == "192.0.2.21"
        assert inv["node-aq9002.example.net"]["groups"] == {"edge"}

    def test_vars_and_children_sections_hold_no_hosts(self):
        inv = parse_inventory(INI)
        assert "not_a_host=1" not in inv and "edge" not in inv

    def test_ansible_inventory_list_json(self):
        inv = parse_inventory(json.dumps(LIST_JSON))
        assert inv["node-aq9001"] == {"ip": "192.0.2.11", "groups": {"edge"}}
        assert "198.51.100.7" in inv

    def test_unpadded_range(self):
        assert set(parse_inventory("[g]\nn[8:10]\n")) == {"n8", "n9", "n10"}


class TestReconcile:
    def test_matches_by_name_ip_and_unique_short_name(self):
        inv = {"node-a.example.net": {"ip": "", "groups": set()},
               "anything": {"ip": "192.0.2.5", "groups": set()},
               "node-c": {"ip": "", "groups": set()}}
        z = [_z("1", "node-a.example.net"), _z("2", "node-b", ["192.0.2.5"]),
             _z("3", "node-c.example.org")]
        r = reconcile(inv, z)
        assert len(r["matched"]) == 3
        assert not r["ansible_only"] and not r["zabbix_only"]

    def test_ambiguous_short_name_never_matches(self):
        inv = {"node-x": {"ip": "", "groups": set()}}
        z = [_z("1", "node-x.site-one.example"), _z("2", "node-x.site-two.example")]
        r = reconcile(inv, z)
        assert [n for n, _ in r["ansible_only"]] == ["node-x"]
        assert len(r["zabbix_only"]) == 2

    def test_ip_drift_when_name_matches_but_ip_does_not(self):
        inv = {"node-a": {"ip": "192.0.2.1", "groups": set()}}
        r = reconcile(inv, [_z("1", "node-a", ["192.0.2.2"])])
        assert r["ip_drift"] == [("node-a", "192.0.2.1", "node-a", ["192.0.2.2"])]

    def test_dns_ansible_host_is_not_judged_as_drift(self):
        inv = {"node-a": {"ip": "node-a.example.net", "groups": set()}}
        r = reconcile(inv, [_z("1", "node-a", ["192.0.2.2"])])
        assert r["ip_drift"] == [] and len(r["matched"]) == 1

    def test_loopback_interface_does_not_pair_hosts(self):
        inv = {"192.0.2.50": {"ip": "", "groups": set()}}
        r = reconcile(inv, [_z("1", "agent-local", ["127.0.0.1"])])
        assert len(r["ansible_only"]) == 1


class TestTool:
    def test_wire_and_report(self, tmp_path):
        p = tmp_path / "inv.ini"
        p.write_text("[edge]\nnode-a ansible_host=192.0.2.1\nnode-gone\n")
        client = RecordingClient({"host.get": [_z("1", "node-a", ["192.0.2.1"]),
                                               _z("2", "mon-box", group="monitoring")]})
        out = run_tool(mod, "reconcile_ansible_inventory", client, inventory_paths=str(p))
        params = client.sent("host.get")
        assert "name" in params["output"] and params["selectInterfaces"] == ["ip"]
        assert "**Ansible ↔ Zabbix: DIFF**" in out
        assert "| node-gone | – | edge |" in out
        assert "mon-box" in out

    def test_clean_register_says_match(self, tmp_path):
        p = tmp_path / "inv.ini"
        p.write_text("node-a\n")
        client = RecordingClient({"host.get": [_z("1", "node-a")]})
        out = run_tool(mod, "reconcile_ansible_inventory", client, inventory_paths=str(p))
        assert "MATCH" in out and "DIFF" not in out

    def test_path_outside_roots_is_refused_without_calling_zabbix(self):
        client = RecordingClient()
        out = run_tool(mod, "reconcile_ansible_inventory", client,
                       inventory_paths="/etc/hosts")
        assert out.startswith("Cannot read inventory") and client.calls == []


class TestReviewFixes:
    def test_host_port_is_stripped_but_ipv6_is_not(self):
        inv = parse_inventory("[g]\nnode-aq9001.example.net:2222\n2001:db8::1\n")
        assert set(inv) == {"node-aq9001.example.net", "2001:db8::1"}

    def test_yaml_inventory_is_refused_not_misread(self):
        import pytest
        with pytest.raises(ValueError, match="ansible-inventory"):
            parse_inventory("all:\n  hosts:\n    a:\n")
        with pytest.raises(ValueError, match="ansible-inventory"):
            parse_inventory("---\nall: {}\n")

    def test_malformed_json_is_a_clean_value_error_or_empty(self):
        assert parse_inventory('{"_meta": null, "g": {"hosts": "x"}}') == {}
        assert set(parse_inventory('{"_meta": {"hostvars": {"a": 5}}}')) == {"a"}

    def test_total_range_expansion_is_capped(self):
        import pytest
        with pytest.raises(ValueError, match="more than"):
            parse_inventory("[g]\na[0:999]b[0:999]\n")

    def test_shared_ip_is_ambiguous_and_never_matches(self):
        inv = {"x": {"ip": "192.0.2.7", "groups": set()}}
        z = [_z("1", "node-aq9001", ["192.0.2.7"]), _z("2", "node-bv9001", ["192.0.2.7"])]
        r = reconcile(inv, z)
        assert len(r["ansible_only"]) == 1 and r["zabbix_matched"] == 0

    def test_two_aliases_of_one_host_count_it_once(self):
        inv = {"a": {"ip": "", "groups": set()}, "192.0.2.1": {"ip": "", "groups": set()}}
        r = reconcile(inv, [_z("1", "a", ["192.0.2.1"])])
        assert r["zabbix_total"] == 1 and r["zabbix_matched"] == 1 and len(r["matched"]) == 2

    def test_ipv6_spelling_is_not_drift(self):
        inv = {"a": {"ip": "2001:DB8:0:0::1", "groups": set()}}
        r = reconcile(inv, [_z("1", "a", ["2001:db8::1"])])
        assert r["ip_drift"] == []


class TestInlineInventory:
    def test_inline_text_for_http_clients(self):
        client = RecordingClient({"host.get": [_z("1", "node-a")]})
        out = run_tool(mod, "reconcile_ansible_inventory", client,
                       inventory_text=json.dumps({"g": {"hosts": ["node-a"]}}))
        assert "MATCH" in out

    def test_nothing_given_says_so_without_calling_zabbix(self):
        client = RecordingClient()
        out = run_tool(mod, "reconcile_ansible_inventory", client)
        assert out == "Pass inventory_paths or inventory_text." and client.calls == []

    def test_bad_inline_yaml_is_named(self):
        out = run_tool(mod, "reconcile_ansible_inventory", RecordingClient(),
                       inventory_text="all:\n  hosts: {}\n")
        assert out.startswith("Cannot read inventory 'inventory_text'")
