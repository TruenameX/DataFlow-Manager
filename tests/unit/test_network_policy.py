from dataclasses import FrozenInstanceError
from ipaddress import ip_network
import socket

import pytest

from dataflow_manager.security.network_policy import (
    DnsResolutionError, NetworkPolicyDenied, PolicyConfigurationError,
    load_network_policy, resolve_destination,
)


VALID = b'''version = 1
[[targets]]
host = "DB.example"
ports = [5432, 5433]
cidrs = ["10.0.0.0/8", "2001:db8::/32"]
'''


def test_deeply_nested_toml_fails_closed(tmp_path):
    path = tmp_path / "allowlist.toml"
    path.write_bytes(b'version=1\ntargets=' + b'[' * 1500 + b'0' + b']' * 1500)
    with pytest.raises(PolicyConfigurationError):
        load_network_policy(path)


def test_policy_snapshot_is_explicit_immutable_and_not_reloaded(tmp_path):
    path = tmp_path / "allowlist.toml"
    path.write_bytes(VALID)
    policy = load_network_policy(path)
    assert len(policy.entries) == 1
    entry = policy.entries[0]
    assert entry.host == "db.example"
    assert entry.ports == frozenset({5432, 5433})
    assert entry.cidrs == (ip_network("10.0.0.0/8"), ip_network("2001:db8::/32"))
    with pytest.raises(FrozenInstanceError):
        entry.host = "changed"
    path.write_bytes(b"broken")
    assert policy.entries[0] == entry
    with pytest.raises(PolicyConfigurationError):
        load_network_policy(path)


@pytest.mark.parametrize("data", [
    b"", b"\xff", b"version = 2", b"version = true\ntargets = []",
    b'version = 1\n[[targets]]\nhost="*"\nports=[5432]\ncidrs=["10.0.0.0/8"]',
    b'version = 1\n[[targets]]\nhost="db.example."\nports=[5432]\ncidrs=["10.0.0.0/8"]',
    b'version = 1\n[[targets]]\nhost="db.example"\nports=[]\ncidrs=["10.0.0.0/8"]',
    b'version = 1\n[[targets]]\nhost="db.example"\nports=[true]\ncidrs=["10.0.0.0/8"]',
    b'version = 1\n[[targets]]\nhost="db.example"\nports=[65536]\ncidrs=["10.0.0.0/8"]',
    b'version = 1\n[[targets]]\nhost="db.example"\nports=[5432,5432]\ncidrs=["10.0.0.0/8"]',
    b'version = 1\n[[targets]]\nhost="db.example"\nports=[5432]\ncidrs=[]',
    b'version = 1\n[[targets]]\nhost="db.example"\nports=[5432]\ncidrs=["10.0.0.1/8"]',
    b'version = 1\n[[targets]]\nhost="db.example"\nports=[5432]\ncidrs=["0.0.0.0/0"]',
    b'version = 1\n[[targets]]\nhost="db.example"\nports=[5432]\ncidrs=["::/0"]',
    VALID + b'extra="synthetic-secret"\n',
    b'x' * 65537,
])
def test_invalid_policy_is_fail_closed_and_error_is_safe(tmp_path, data):
    path = tmp_path / "allowlist.toml"
    path.write_bytes(data)
    with pytest.raises(PolicyConfigurationError) as captured:
        load_network_policy(path)
    assert str(captured.value) == "network_policy_unavailable"
    assert "synthetic-secret" not in repr(captured.value)
    assert captured.value.__cause__ is None


def test_missing_policy_fails_without_exposing_path(tmp_path):
    with pytest.raises(PolicyConfigurationError) as captured:
        load_network_policy(tmp_path / "synthetic-secret")
    assert "synthetic-secret" not in str(captured.value)


def test_duplicate_canonical_hosts_rejected(tmp_path):
    path = tmp_path / "policy.toml"
    path.write_bytes(VALID + b'''[[targets]]
host = "db.example"
ports = [5432]
cidrs = ["10.0.0.0/8"]
''')
    with pytest.raises(PolicyConfigurationError):
        load_network_policy(path)


def test_literal_hosts_use_existing_b07_representation(tmp_path):
    path = tmp_path / "policy.toml"
    path.write_text('''version = 1
[[targets]]
host = "::ffff:7f00:1"
ports = [5432]
cidrs = ["127.0.0.1/32"]
''')
    assert load_network_policy(path).entries[0].host == "::ffff:127.0.0.1"


def test_mapped_network_is_canonicalized_before_policy_comparison(tmp_path):
    path = tmp_path / "policy.toml"
    path.write_text('''version = 1
[[targets]]
host = "example.test"
ports = [5432]
cidrs = ["::ffff:127.0.0.0/104"]
''')
    assert load_network_policy(path).entries[0].cidrs == (ip_network("127.0.0.0/8"),)


def record(ip, port=5432, *, family=socket.AF_INET, scope=0):
    address = (ip, port) if family == socket.AF_INET else (ip, port, 0, scope)
    return family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", address


@pytest.fixture
def network_policy(tmp_path):
    path = tmp_path / "policy.toml"
    path.write_bytes(VALID)
    return load_network_policy(path)


def test_deny_unknown_host_or_port_before_any_dns(network_policy):
    def forbidden(*args, **kwargs):
        pytest.fail("resolver called for denied host or port")
    for host, port in (("other.example", 5432), ("db.example", 9999), ("db.example", True)):
        with pytest.raises(NetworkPolicyDenied):
            resolve_destination(network_policy, host, port, resolver=forbidden)


def test_dns_answer_is_resolved_once_validated_and_pinned(network_policy):
    calls = []
    def resolver(host, port, **kwargs):
        calls.append((host, port, kwargs))
        return [record("10.2.3.5"), record("10.2.3.4"),
                record("2001:db8::5", family=socket.AF_INET6)]
    result = resolve_destination(network_policy, "DB.example", 5432, resolver=resolver)
    assert (result.host, result.hostaddr, result.port) == ("db.example", "10.2.3.4", 5432)
    assert len(calls) == 1 and calls[0][:2] == ("db.example", 5432)


def test_mixed_answer_is_denied_without_selecting_allowed_ip(network_policy):
    def resolver(*args, **kwargs):
        return [record("10.2.3.4"), record("127.0.0.1")]
    with pytest.raises(NetworkPolicyDenied):
        resolve_destination(network_policy, "db.example", 5432, resolver=resolver)


def test_mapped_ipv6_is_checked_as_ipv4(network_policy):
    def resolver(*args, **kwargs):
        return [record("::ffff:10.2.3.4", family=socket.AF_INET6)]
    assert resolve_destination(network_policy, "db.example", 5432, resolver=resolver).hostaddr == "10.2.3.4"


def test_literal_host_does_not_call_dns_and_is_checked(tmp_path):
    path = tmp_path / "policy.toml"
    path.write_text('''version = 1
[[targets]]
host = "::ffff:7f00:1"
ports = [5432]
cidrs = ["127.0.0.1/32"]
''')
    def forbidden(*args, **kwargs):
        pytest.fail("DNS called for literal")
    result = resolve_destination(load_network_policy(path), "::ffff:127.0.0.1", 5432, resolver=forbidden)
    assert result.host == "::ffff:127.0.0.1" and result.hostaddr == "127.0.0.1"


@pytest.mark.parametrize("records", [
    [record("127.0.0.1")],
    [record("10.2.3.4", port=6543)],
    [record("ff02::1", family=socket.AF_INET6)],
    [record("fe80::1", family=socket.AF_INET6, scope=2)],
    [(socket.AF_UNIX, socket.SOCK_STREAM, 0, "", ("/tmp/socket", 5432))],
    [record("not-an-address")],
])
def test_invalid_or_forbidden_dns_records_fail_closed(network_policy, records):
    with pytest.raises(NetworkPolicyDenied):
        resolve_destination(network_policy, "db.example", 5432, resolver=lambda *a, **k: records)


def test_dns_failure_has_safe_error_and_is_not_policy_allow(network_policy):
    def failed(*args, **kwargs):
        raise socket.gaierror("synthetic-secret")
    for resolver in (failed, lambda *a, **k: []):
        with pytest.raises(DnsResolutionError) as captured:
            resolve_destination(network_policy, "db.example", 5432, resolver=resolver)
        assert str(captured.value) == "dns_error" and "synthetic-secret" not in repr(captured.value)


def test_excessive_dns_answer_fails_closed(network_policy):
    with pytest.raises(NetworkPolicyDenied):
        resolve_destination(network_policy, "db.example", 5432,
                            resolver=lambda *a, **k: [record("10.2.3.4")] * 257)


def test_ambiguous_numeric_hostname_cannot_bypass_actual_address_check(tmp_path):
    path = tmp_path / "policy.toml"
    path.write_text('''version = 1
[[targets]]
host = "2130706433"
ports = [5432]
cidrs = ["10.0.0.0/8"]
''')
    with pytest.raises(NetworkPolicyDenied):
        resolve_destination(load_network_policy(path), "2130706433", 5432,
                            resolver=lambda *a, **k: [record("127.0.0.1")])
