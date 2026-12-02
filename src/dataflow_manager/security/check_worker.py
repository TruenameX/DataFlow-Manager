"""Private one-shot worker for a single source check.

Input arrives only over the supervisor's stdin pipe; output is a fixed, small
JSON result and never contains the input, exceptions or driver diagnostics.
"""
from ipaddress import ip_network
import json
import sys

from dataflow_manager.security.check_errors import TargetFailure
from dataflow_manager.security.crypto import CryptoError, CryptoService
from dataflow_manager.security.network_policy import (
    DnsResolutionError, NetworkPolicy, NetworkPolicyDenied, NetworkTarget,
    resolve_destination,
)
from dataflow_manager.security.source_connector import (
    ConnectorCleanupError, ConnectorUnavailable, connect_checked,
)


def _execute(payload):
    try:
        if type(payload) is not dict or set(payload) != {
            "host", "port", "database", "username", "token", "fernet_key", "ca_file", "policy"
        }:
            raise ValueError
        entries = []
        targets = payload["policy"]
        if type(targets) is not list or len(targets) > 1:
            raise ValueError
        for entry in targets:
            if type(entry) is not dict or set(entry) != {"host", "ports", "cidrs"}:
                raise ValueError
            if type(entry["host"]) is not str or type(entry["ports"]) is not list or type(entry["cidrs"]) is not list:
                raise ValueError
            ports = frozenset(entry["ports"])
            networks = tuple(ip_network(value, strict=True) for value in entry["cidrs"])
            if (not ports or not networks or len(ports) > 256 or len(networks) > 256
                    or any(type(port) is not int or not 1 <= port <= 65535 for port in ports)
                    or any(net.prefixlen == 0 for net in networks)):
                raise ValueError
            entries.append(NetworkTarget(entry["host"], ports, networks))
        password = CryptoService(payload["fernet_key"]).decrypt(payload["token"])
        destination = resolve_destination(NetworkPolicy(tuple(entries)), payload["host"], payload["port"])
        connect_checked(destination, database=payload["database"], username=payload["username"],
                        password=password, ca_file=payload["ca_file"])
        return {"status": "success"}
    except NetworkPolicyDenied:
        return {"status": "failed", "error_category": "network_policy_denied"}
    except DnsResolutionError:
        return {"status": "failed", "error_category": "dns_error"}
    except TargetFailure as error:
        return {"status": "failed", "error_category": error.category.value}
    except ConnectorUnavailable:
        return {"operation_error": "operation_unavailable"}
    except CryptoError:
        return {"operation_error": "internal_error"}
    except (ConnectorCleanupError, Exception):
        return {"operation_error": "internal_error"}


def main():
    if sys.argv[1:] == ["--ready"]:
        # Readiness is signalled before receiving any credentials. Each process
        # still consumes exactly one payload and exits.
        sys.stdout.buffer.write(b"READY\n")
        sys.stdout.buffer.flush()
    try:
        raw = sys.stdin.buffer.read(65537)
        if not raw or len(raw) > 65536:
            raise ValueError
        payload = json.loads(raw)
        result = _execute(payload)
    except Exception:
        result = {"operation_error": "internal_error"}
    sys.stdout.write(json.dumps(result, separators=(",", ":")))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
