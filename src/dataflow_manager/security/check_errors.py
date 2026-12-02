"""Safe, closed failure projections for a source connection check.

Callers must only project failures at the matching target stage.  In
particular, a missing CA file, a broken executor, or a crypto error is an
operation error, not a failed target check.
"""

from enum import Enum
import socket
import ssl

import psycopg


class CheckCategory(str, Enum):
    NETWORK_POLICY_DENIED = "network_policy_denied"
    DNS_ERROR = "dns_error"
    CONNECTION_ERROR = "connection_error"
    TLS_ERROR = "tls_error"
    AUTHENTICATION_ERROR = "authentication_error"
    TIMEOUT = "timeout"
    UNKNOWN_ERROR = "unknown_error"


class TargetFailure(Exception):
    """A known target-stage failure containing only an approved category."""

    def __init__(self, category: CheckCategory):
        if not isinstance(category, CheckCategory):
            raise TypeError("invalid check category")
        self.category = category
        super().__init__(category.value)


def classify_driver_error(error: psycopg.Error) -> CheckCategory:
    """Use only structured driver evidence, never the exception message.

    On the tested libpq stack TLS and startup errors commonly arrive as an
    OperationalError without SQLSTATE; their cause cannot be inferred safely.
    """
    if not isinstance(error, psycopg.Error):
        raise TypeError("expected a driver error")
    state = error.sqlstate
    if isinstance(state, str) and len(state) == 5 and state.startswith("28"):
        return CheckCategory.AUTHENTICATION_ERROR
    return CheckCategory.UNKNOWN_ERROR


def classify_resolution_error(error: socket.gaierror) -> CheckCategory:
    """Only an explicit resolver failure is evidence of a DNS failure."""
    if not isinstance(error, socket.gaierror):
        raise TypeError("expected a resolver error")
    return CheckCategory.DNS_ERROR


def classify_socket_error(error: OSError) -> CheckCategory:
    """Map typed socket evidence without inspecting localized messages."""
    if isinstance(error, ssl.SSLCertVerificationError):
        return CheckCategory.TLS_ERROR
    if isinstance(error, TimeoutError):
        return CheckCategory.TIMEOUT
    if isinstance(error, (ConnectionRefusedError, ConnectionResetError,
                          ConnectionAbortedError, BrokenPipeError)):
        return CheckCategory.CONNECTION_ERROR
    if not isinstance(error, OSError):
        raise TypeError("expected a socket error")
    return CheckCategory.UNKNOWN_ERROR
