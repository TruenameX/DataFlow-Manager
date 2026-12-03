"""One isolated metadata operation; credentials enter through stdin only."""
import json
import os
import resource
import signal
import sys
from ipaddress import ip_network

import psycopg

from dataflow_manager.db.session import check_libpq_capability
from dataflow_manager.security.crypto import CryptoService
from dataflow_manager.security.network_policy import (
    NetworkPolicy, NetworkTarget, resolve_destination, NetworkPolicyDenied, DnsResolutionError,
)
from dataflow_manager.security.source_connector import _validated_parameters
from dataflow_manager.security.check_errors import classify_driver_error
from dataflow_manager.metadata.catalog import collect, CatalogFailure, MAX_BYTES


def execute(payload):
    connection = None
    try:
        if set(payload) != {'host','port','database','username','token','fernet_key',
                            'ca_file','policy','schemas','discover'}:
            raise ValueError
        schemas = payload['schemas']
        if (type(schemas) is not list or len(schemas) > 100
                or any(type(s) is not str or not 1 <= len(s.encode()) <= 63 or '\x00' in s for s in schemas)
                or len(schemas) != len(set(schemas)) or type(payload['discover']) is not bool
                or (not schemas and not payload['discover'])):
            raise ValueError
        entries = []
        if type(payload['policy']) is not list or len(payload['policy']) > 1:
            raise ValueError
        for item in payload['policy']:
            if set(item) != {'host','ports','cidrs'}:
                raise ValueError
            ports = frozenset(item['ports'])
            networks = tuple(ip_network(n, strict=True) for n in item['cidrs'])
            if (not ports or len(ports)>256 or not networks or len(networks)>256
                    or any(type(p) is not int or not 1<=p<=65535 for p in ports)
                    or any(n.prefixlen==0 for n in networks)):
                raise ValueError
            entries.append(NetworkTarget(item['host'], ports, networks))
        if any(k.startswith('PG') for k in os.environ):
            raise ValueError
        password = CryptoService(payload['fernet_key']).decrypt(payload['token'])
        destination = resolve_destination(NetworkPolicy(tuple(entries)), payload['host'], payload['port'])
        ca = _validated_parameters(destination, payload['database'], payload['username'], password, payload['ca_file'])
        if check_libpq_capability().version < 180000:
            return {'error': 'operation_unavailable'}
        connection = psycopg.connect(
            host=destination.host, hostaddr=destination.hostaddr, port=destination.port,
            dbname=payload['database'], user=payload['username'], password=password,
            sslmode='verify-full', sslrootcert=ca, sslcertmode='disable',
            gssencmode='disable', require_auth='scram-sha-256', passfile=os.devnull,
            connect_timeout=10, autocommit=True,
            options='-c default_transaction_read_only=on -c search_path=pg_catalog',
        )
        del password
        return {'result': collect(connection, schemas, discover=payload['discover'])}
    except NetworkPolicyDenied:
        return {'error':'network_policy_denied'}
    except DnsResolutionError:
        return {'error':'dns_error'}
    except CatalogFailure as error:
        return {'error':error.code}
    except psycopg.Error as error:
        if error.sqlstate == '42501':
            return {'error':'insufficient_privilege'}
        if error.sqlstate in ('57014','55P03'):
            return {'error':'timeout'}
        return {'error':classify_driver_error(error).value}
    except Exception:
        return {'error':'internal_error'}
    finally:
        if connection is not None:
            connection.close()


def main():
    try:
        # Independent wall-clock fence also survives loss of the API parent.
        # SIGALRM's default action terminates the worker and closes its sockets;
        # no Python callback can be delayed by a blocking libpq call.
        signal.signal(signal.SIGALRM, signal.SIG_DFL)
        signal.setitimer(signal.ITIMER_REAL, 58)
        resource.setrlimit(resource.RLIMIT_CPU, (30,30))
        resource.setrlimit(resource.RLIMIT_NOFILE, (64,64))
        # Address-space limits are reliable on Linux; Darwin ignores RLIMIT_AS.
        if sys.platform != 'darwin':
            resource.setrlimit(resource.RLIMIT_AS, (1024**3,1024**3))
        raw = sys.stdin.buffer.read(65537)
        if len(raw)>65536:
            raise ValueError
        payload = json.loads(raw)
        result = execute(payload)
        del raw, payload
        data = json.dumps(result, ensure_ascii=True).encode()
        if len(data)>MAX_BYTES+1024:
            data = b'{"error":"result_limit"}'
    except Exception:
        data = b'{"error":"internal_error"}'
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


if __name__ == '__main__':
    main()
