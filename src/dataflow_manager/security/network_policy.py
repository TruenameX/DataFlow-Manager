"""Explicit, fail-closed local network-policy configuration.

Loading is explicit: this module does not access the filesystem at import.
Callers own the lifetime of the immutable snapshot and any error projection.
"""

from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Address, IPv6Network, ip_address, ip_network
from os import PathLike
from pathlib import Path
import socket
import tomllib

from dataflow_manager.api.schemas import _host


class PolicyConfigurationError(Exception):
    """The policy is missing or unusable; the underlying input is not exposed."""

    def __init__(self):
        super().__init__("network_policy_unavailable")


class NetworkPolicyDenied(Exception):
    def __init__(self):
        super().__init__("network_policy_denied")


class DnsResolutionError(Exception):
    def __init__(self):
        super().__init__("dns_error")


@dataclass(frozen=True, slots=True)
class NetworkTarget:
    host: str
    ports: frozenset[int]
    cidrs: tuple[IPv4Network | IPv6Network, ...]


@dataclass(frozen=True, slots=True)
class NetworkPolicy:
    entries: tuple[NetworkTarget, ...]


@dataclass(frozen=True, slots=True)
class PinnedDestination:
    host: str
    hostaddr: str
    port: int


_MAX_POLICY_BYTES = 65536
_MAX_TARGETS = 256
_MAX_VALUES_PER_TARGET = 256


def _network(value: str) -> IPv4Network | IPv6Network:
    network = ip_network(value, strict=True)
    if isinstance(network, IPv6Network) and network.prefixlen >= 96:
        mapped = network.network_address.ipv4_mapped
        if mapped is not None:
            return ip_network((mapped, network.prefixlen - 96), strict=True)
    return network


def _parse_policy(data: bytes) -> NetworkPolicy:
    try:
        document = tomllib.loads(data.decode("utf-8"))
        if (set(document) != {"version", "targets"}
                or type(document["version"]) is not int or document["version"] != 1):
            raise ValueError
        targets = document["targets"]
        if not isinstance(targets, list) or not 1 <= len(targets) <= _MAX_TARGETS:
            raise ValueError
        result = []
        seen = set()
        for target in targets:
            if not isinstance(target, dict) or set(target) != {"host", "ports", "cidrs"}:
                raise ValueError
            host = target["host"]
            if not isinstance(host, str):
                raise ValueError
            host = _host(host)
            if host in seen:
                raise ValueError
            seen.add(host)
            ports = target["ports"]
            if (not isinstance(ports, list) or not 1 <= len(ports) <= _MAX_VALUES_PER_TARGET
                    or any(type(port) is not int or not 1 <= port <= 65535 for port in ports)
                    or len(set(ports)) != len(ports)):
                raise ValueError
            cidrs = target["cidrs"]
            if (not isinstance(cidrs, list) or not 1 <= len(cidrs) <= _MAX_VALUES_PER_TARGET
                    or any(not isinstance(value, str) or "/" not in value for value in cidrs)):
                raise ValueError
            networks = tuple(_network(value) for value in cidrs)
            if any(network.prefixlen == 0 for network in networks) or len(set(networks)) != len(networks):
                raise ValueError
            result.append(NetworkTarget(host, frozenset(ports), networks))
        return NetworkPolicy(tuple(result))
    except (UnicodeError, ValueError, TypeError, KeyError, RecursionError, tomllib.TOMLDecodeError):
        raise PolicyConfigurationError() from None


def load_network_policy(path: str | PathLike[str]) -> NetworkPolicy:
    """Read and validate a single immutable snapshot, or fail closed safely."""
    try:
        with Path(path).open("rb") as stream:
            data = stream.read(_MAX_POLICY_BYTES + 1)
        if len(data) > _MAX_POLICY_BYTES:
            raise PolicyConfigurationError()
    except (OSError, ValueError, TypeError):
        raise PolicyConfigurationError() from None
    return _parse_policy(data)


def _canonical_ip(value: str):
    if not isinstance(value, str) or "%" in value:
        raise NetworkPolicyDenied()
    try:
        address = ip_address(value)
    except ValueError:
        raise NetworkPolicyDenied() from None
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.is_multicast or address.is_unspecified or str(address) == "255.255.255.255":
        raise NetworkPolicyDenied()
    return address


def resolve_destination(policy: NetworkPolicy, host: str, port: int, *, resolver=None) -> PinnedDestination:
    """Resolve once and return one pinned address; call inside the deadline-controlled worker.

    An unlisted host or port is rejected before DNS. Every returned A/AAAA must
    satisfy the named target's CIDRs; mixed answers are denied in full.
    """
    try:
        if not isinstance(host, str) or type(port) is not int or not 1 <= port <= 65535:
            raise ValueError
        canonical = _host(host)
    except (ValueError, TypeError):
        raise NetworkPolicyDenied() from None
    entry = next((item for item in policy.entries if item.host == canonical), None)
    if entry is None or port not in entry.ports:
        raise NetworkPolicyDenied()

    try:
        ip_address(canonical)
    except ValueError:
        if resolver is None:
            resolver = socket.getaddrinfo
        try:
            records = resolver(canonical, port, family=socket.AF_UNSPEC,
                               type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        except OSError:
            raise DnsResolutionError() from None
        if not isinstance(records, (list, tuple)) or not records:
            raise DnsResolutionError()
        if len(records) > _MAX_VALUES_PER_TARGET:
            raise NetworkPolicyDenied()
        addresses = []
        for record in records:
            try:
                family, socktype, protocol, _, sockaddr = record
                if (family not in (socket.AF_INET, socket.AF_INET6)
                        or socktype != socket.SOCK_STREAM or protocol not in (0, socket.IPPROTO_TCP)
                        or not isinstance(sockaddr, tuple) or len(sockaddr) < 2
                        or sockaddr[1] != port
                        or (family == socket.AF_INET6 and (len(sockaddr) != 4 or sockaddr[2] != 0 or sockaddr[3] != 0))
                        or (family == socket.AF_INET and len(sockaddr) != 2)):
                    raise NetworkPolicyDenied()
                raw = ip_address(sockaddr[0])
                if raw.version != (4 if family == socket.AF_INET else 6):
                    raise NetworkPolicyDenied()
                addresses.append(_canonical_ip(sockaddr[0]))
            except (TypeError, ValueError, IndexError):
                raise NetworkPolicyDenied() from None
    else:
        addresses = [_canonical_ip(canonical)]

    if any(not any(address in network for network in entry.cidrs) for address in addresses):
        raise NetworkPolicyDenied()
    chosen = min(addresses, key=lambda address: (address.version, int(address)))
    return PinnedDestination(canonical, str(chosen), port)
