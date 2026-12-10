"""Pinned HTTPS transport for the trusted loopback connector profile.

URL identity stays the configured hostname for Host/signature/SNI verification;
socket creation uses the one policy-checked address. Redirects, proxies, retries,
alternate endpoints and ambient credential discovery are not transport options.
"""
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit
from dataflow_manager.security.network_policy import resolve_destination,NetworkPolicyDenied,DnsResolutionError
from .sdk import ConnectorError


def pinned_destination(policy, host, port):
    try:dest = resolve_destination(policy, host, port)
    except NetworkPolicyDenied:raise ConnectorError('network_policy_denied') from None
    except DnsResolutionError:raise ConnectorError('dns_error') from None
    if not ip_address(dest.hostaddr).is_loopback:
        raise ConnectorError("network_policy_denied")
    return dest


def pinned_pool(destination, ca_file):
    import ssl
    import urllib3
    from urllib3.connection import HTTPSConnection
    from urllib3.connectionpool import HTTPSConnectionPool
    from urllib3.util.connection import create_connection

    ca = Path(ca_file)
    if not ca.is_absolute() or not ca.is_file():
        raise ConnectorError("tls_error")
    context = ssl.create_default_context(cafile=str(ca))
    context.minimum_version = ssl.TLSVersion.TLSv1_2

    class PinnedConnection(HTTPSConnection):
        def _new_conn(self):
            if self.host != destination.host or self.port != destination.port:
                raise ConnectorError("network_policy_denied")
            return create_connection((destination.hostaddr, destination.port), self.timeout,
                source_address=self.source_address, socket_options=self.socket_options)

    class PinnedConnectionPool(HTTPSConnectionPool):
        ConnectionCls = PinnedConnection

        def urlopen(self, method, url, **kwargs):
            kwargs["retries"] = False
            kwargs["redirect"] = False
            response = super().urlopen(method, url, **kwargs)
            if 300 <= response.status < 400:
                response.close()
                raise ConnectorError("network_policy_denied")
            return response

    class PinnedPool(urllib3.PoolManager):
        def __init__(self):
            super().__init__(num_pools=1, maxsize=2, block=True, ssl_context=context,
                cert_reqs="CERT_REQUIRED", assert_hostname=destination.host, server_hostname=destination.host,
                retries=False)
            self.pool_classes_by_scheme = {"https": PinnedConnectionPool}

        def connection_from_host(self, host, port=None, scheme="http", pool_kwargs=None):
            if (scheme, host, port or 443) != ("https", destination.host, destination.port):
                raise ConnectorError("network_policy_denied")
            return super().connection_from_host(host, port, scheme, pool_kwargs)

        def urlopen(self, method, url, redirect=False, **kwargs):
            parsed = urlsplit(url)
            if parsed.username or parsed.password or parsed.fragment:
                raise ConnectorError("network_policy_denied")
            if (parsed.scheme, parsed.hostname, parsed.port or 443) != ("https", destination.host, destination.port):
                raise ConnectorError("network_policy_denied")
            kwargs["retries"] = False
            response = super().urlopen(method, url, redirect=False, **kwargs)
            if 300 <= response.status < 400:
                response.close()
                raise ConnectorError("network_policy_denied")
            return response

    return PinnedPool()
