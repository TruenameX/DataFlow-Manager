import socket
import ssl

import psycopg
import pytest

from dataflow_manager.security.check_errors import (
    CheckCategory, TargetFailure, classify_driver_error,
    classify_resolution_error, classify_socket_error,
)


@pytest.mark.parametrize("category", list(CheckCategory))
def test_closed_catalogue_is_safe(category):
    error = TargetFailure(category)
    assert str(error) == category.value
    assert error.category is category
    with pytest.raises(TypeError):
        TargetFailure(category.value)


def test_driver_structured_auth_and_unclassified_connection_errors():
    assert classify_driver_error(psycopg.errors.InvalidPassword("synthetic-secret")) is CheckCategory.AUTHENTICATION_ERROR
    assert classify_driver_error(psycopg.OperationalError("synthetic-secret 28P01")) is CheckCategory.UNKNOWN_ERROR
    assert classify_driver_error(psycopg.errors.SyntaxError("synthetic-secret")) is CheckCategory.UNKNOWN_ERROR
    with pytest.raises(TypeError, match="expected a driver error"):
        classify_driver_error(RuntimeError("synthetic-secret"))


@pytest.mark.parametrize("error, expected", [
    (ssl.SSLCertVerificationError("synthetic-secret"), CheckCategory.TLS_ERROR),
    (TimeoutError("synthetic-secret"), CheckCategory.TIMEOUT),
    (ConnectionRefusedError("synthetic-secret"), CheckCategory.CONNECTION_ERROR),
    (ConnectionResetError("synthetic-secret"), CheckCategory.CONNECTION_ERROR),
    (OSError("synthetic-secret"), CheckCategory.UNKNOWN_ERROR),
])
def test_typed_socket_errors_are_not_classified_by_message(error, expected):
    result = classify_socket_error(error)
    assert result is expected
    assert "synthetic-secret" not in result.value


def test_resolver_error_is_dns_and_other_exception_is_rejected():
    assert classify_resolution_error(socket.gaierror("synthetic-secret")) is CheckCategory.DNS_ERROR
    with pytest.raises(TypeError):
        classify_resolution_error(ValueError("synthetic-secret"))
