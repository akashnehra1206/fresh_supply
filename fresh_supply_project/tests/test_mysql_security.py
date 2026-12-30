from __future__ import annotations

import ssl
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.mysql_security import (  # noqa: E402
    MySQLTLSConfigurationError,
    build_mysql_tls_connect_args,
)
from src.persistence import create_database_engine  # noqa: E402
from src.tenant_database import _tenant_user_creation_sql  # noqa: E402


def test_disabled_tls_keeps_local_mysql_compatible():
    assert build_mysql_tls_connect_args(mode="disabled") == {}


def test_required_tls_uses_verified_context_and_requires_tls_12_or_newer():
    connect_args = build_mysql_tls_connect_args(mode="required")
    context = connect_args["ssl"]

    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert context.minimum_version >= ssl.TLSVersion.TLSv1_2


def test_custom_ca_pem_is_loaded_as_the_trust_source(monkeypatch):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    create_context = Mock(return_value=context)
    monkeypatch.setattr("src.mysql_security.ssl.create_default_context", create_context)

    result = build_mysql_tls_connect_args(
        mode="required",
        ca_pem="-----BEGIN CERTIFICATE-----\nexample\n-----END CERTIFICATE-----",
    )

    create_context.assert_called_once_with(
        cafile=None,
        cadata="-----BEGIN CERTIFICATE-----\nexample\n-----END CERTIFICATE-----",
    )
    assert result["ssl"] is context


def test_custom_ca_path_must_exist(tmp_path: Path):
    missing = tmp_path / "missing-ca.pem"
    with pytest.raises(MySQLTLSConfigurationError, match="does not exist"):
        build_mysql_tls_connect_args(mode="required", ca_path=str(missing))


def test_tls_configuration_rejects_conflicting_or_inconsistent_settings():
    with pytest.raises(MySQLTLSConfigurationError, match="not both"):
        build_mysql_tls_connect_args(
            mode="required",
            ca_pem="certificate",
            ca_path="/tmp/ca.pem",
        )

    with pytest.raises(MySQLTLSConfigurationError, match="disabled"):
        build_mysql_tls_connect_args(mode="disabled", ca_pem="certificate")

    with pytest.raises(MySQLTLSConfigurationError, match="must be"):
        build_mysql_tls_connect_args(mode="verify")


def test_database_engine_passes_verified_tls_context_to_pymysql(monkeypatch):
    sentinel = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    engine = object()
    create_engine = Mock(return_value=engine)
    monkeypatch.setattr("src.persistence.create_engine", create_engine)

    result = create_database_engine(
        "mysql+pymysql://user:password@db.example.test:3306/fresh_supply",
        connect_args={"ssl": sentinel},
    )

    assert result is engine
    kwargs = create_engine.call_args.kwargs
    assert kwargs["connect_args"]["ssl"] is sentinel
    assert kwargs["pool_pre_ping"] is True


def test_tenant_user_can_be_provisioned_with_ssl_required():
    sql = _tenant_user_creation_sql("fsu_example", require_ssl=True)
    assert "IDENTIFIED BY %s" in sql
    assert "REQUIRE SSL" in sql


def test_tenant_user_ssl_requirement_is_optional_for_local_test_databases():
    sql = _tenant_user_creation_sql("fsu_example", require_ssl=False)
    assert "IDENTIFIED BY %s" in sql
    assert "REQUIRE SSL" not in sql
