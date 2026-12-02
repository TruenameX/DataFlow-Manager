"""One checked PostgreSQL connection; no SQL, pooling or implicit retries."""

from ipaddress import ip_address
import os
from pathlib import Path

import psycopg

from dataflow_manager.api.schemas import _host, _literal, _password
from dataflow_manager.db.session import ClientUnsupportedError, check_libpq_capability
from dataflow_manager.security.check_errors import TargetFailure, classify_driver_error
from dataflow_manager.security.network_policy import PinnedDestination


class ConnectorUnavailable(Exception):
    """Local source-check configuration or client capability is unavailable."""

    def __init__(self):
        super().__init__("connector_unavailable")


class ConnectorCleanupError(Exception):
    """A target connection could not be confirmed closed."""

    def __init__(self):
        super().__init__("connector_cleanup_failed")


def _validated_parameters(destination, database, username, password, ca_file):
    try:
        if not isinstance(destination, PinnedDestination):
            raise ValueError
        if _host(destination.host) != destination.host:
            raise ValueError
        address = ip_address(destination.hostaddr)
        if str(address) != destination.hostaddr or address.is_multicast or address.is_unspecified:
            raise ValueError
        if type(destination.port) is not int or not 1 <= destination.port <= 65535:
            raise ValueError
        _literal(database, database=True)
        _literal(username, database=False)
        _password(password)
        if not isinstance(ca_file, (str, os.PathLike)):
            raise ValueError
        ca = Path(ca_file)
        if not ca.is_absolute():
            raise ValueError
        # Fail before connecting when trust material cannot be read.  libpq
        # still performs all certificate-chain and hostname verification.
        with ca.open("rb") as stream:
            if not stream.read(1):
                raise ValueError
        return str(ca)
    except (ValueError, TypeError, OSError):
        raise ConnectorUnavailable() from None


def connect_checked(destination: PinnedDestination, *, database: str, username: str,
                    password: str, ca_file: str) -> None:
    """Check one policy-pinned destination, closing its physical connection.

    Must run only under the managed worker deadline.  Ambient PG variables are
    rejected, explicit passfile and sslcertmode disable incidental credentials;
    the supervising process is responsible for stopping a stalled libpq call.
    """
    if any(key.startswith("PG") for key in os.environ):
        raise ConnectorUnavailable()
    ca_path = _validated_parameters(destination, database, username, password, ca_file)
    try:
        capability = check_libpq_capability()
        # sslcertmode=disable is required to avoid ambient client certificates.
        if capability.version < 180000:
            raise ConnectorUnavailable()
    except ClientUnsupportedError:
        raise ConnectorUnavailable() from None

    try:
        connection = psycopg.connect(
            host=destination.host, hostaddr=destination.hostaddr, port=destination.port,
            dbname=database, user=username, password=password,
            sslmode="verify-full", sslrootcert=ca_path, sslcertmode="disable",
            gssencmode="disable", require_auth="scram-sha-256", passfile=os.devnull,
            autocommit=True,
        )
    except psycopg.Error as error:
        raise TargetFailure(classify_driver_error(error)) from None
    try:
        connection.close()
    except Exception:
        raise ConnectorCleanupError() from None
