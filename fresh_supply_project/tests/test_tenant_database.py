from __future__ import annotations

import os
import secrets
import sys
import uuid
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.identity import provision_tenant
from src.persistence import (
    ControlPlaneBase,
    TenantDatabaseRegistry,
    TenantMembership,
    UserIdentity,
    create_database_engine,
)
from src.tenant_database import (
    TenantDatabaseAccessError,
    drop_tenant_database_for_test,
    resolve_tenant_database_route,
    resolve_tenant_database_url,
)


def make_control_engine():
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    ControlPlaneBase.metadata.create_all(engine)
    return engine


def add_identity_and_membership(engine, *, tenant_id: str, identity_id: str, role="owner"):
    with Session(engine) as session, session.begin():
        session.add(
            UserIdentity(
                identity_id=identity_id,
                issuer="https://accounts.example.test",
                subject=f"subject-{identity_id}",
                email=f"{identity_id}@example.test",
                display_name="Tenant Test User",
                email_verified=True,
                status="active",
                created_at=datetime.utcnow(),
            )
        )
        session.add(
            TenantMembership(
                membership_id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                identity_id=identity_id,
                role=role,
                status="active",
                joined_at=datetime.utcnow(),
            )
        )
        session.add(
            TenantDatabaseRegistry(
                tenant_id=tenant_id,
                database_name=f"db_{tenant_id.replace('-', '_')}",
                database_username=f"user_{identity_id.replace('-', '_')[:20]}",
                connection_secret_ref=f"SECRET_{tenant_id.upper().replace('-', '_')}",
                provisioning_status="ready",
                created_at=datetime.utcnow(),
                provisioned_at=datetime.utcnow(),
            )
        )


def test_database_route_requires_active_identity_membership_before_reading_secret():
    engine = make_control_engine()
    provision_tenant(engine, tenant_id="tenant-a", tenant_name="Buyer A")
    add_identity_and_membership(engine, tenant_id="tenant-a", identity_id="identity-a")

    route = resolve_tenant_database_route(
        engine, identity_id="identity-a", tenant_id="tenant-a"
    )
    assert route.tenant_id == "tenant-a"
    assert route.database_name == "db_tenant_a"
    assert route.database_username == "user_identity_a"
    assert route.connection_secret_ref == "SECRET_TENANT_A"

    called = []
    url = "mysql+pymysql://user_identity_a:strong-password@mysql.example.test:3306/db_tenant_a"
    resolved = resolve_tenant_database_url(
        route,
        secret_resolver=lambda key: called.append(key) or url,
    )
    assert resolved == url
    assert called == ["SECRET_TENANT_A"]


def test_user_without_membership_cannot_resolve_tenant_database_or_read_secret():
    engine = make_control_engine()
    provision_tenant(engine, tenant_id="tenant-a", tenant_name="Buyer A")
    add_identity_and_membership(engine, tenant_id="tenant-a", identity_id="identity-a")
    called = []

    with pytest.raises(TenantDatabaseAccessError, match="No active membership"):
        resolve_tenant_database_route(
            engine, identity_id="identity-b", tenant_id="tenant-a"
        )
    assert called == []


def test_provisioning_or_failed_registry_is_not_routable():
    engine = make_control_engine()
    provision_tenant(engine, tenant_id="tenant-a", tenant_name="Buyer A")
    add_identity_and_membership(engine, tenant_id="tenant-a", identity_id="identity-a")
    with Session(engine) as session, session.begin():
        registry = session.get(TenantDatabaseRegistry, "tenant-a")
        registry.provisioning_status = "provisioning"

    with pytest.raises(TenantDatabaseAccessError, match="No active membership"):
        resolve_tenant_database_route(
            engine, identity_id="identity-a", tenant_id="tenant-a"
        )


@pytest.mark.parametrize(
    "url",
    [
        "mysql+pymysql://user_identity_a:password@mysql.example.test:3306/another_database",
        "mysql+pymysql://different_user:password@mysql.example.test:3306/db_tenant_a",
        "sqlite+pysqlite:///not_mysql.db",
        "mysql+pymysql://user_identity_a@mysql.example.test:3306/db_tenant_a",
    ],
)
def test_secret_url_must_match_database_and_username_from_registry(url):
    engine = make_control_engine()
    provision_tenant(engine, tenant_id="tenant-a", tenant_name="Buyer A")
    add_identity_and_membership(engine, tenant_id="tenant-a", identity_id="identity-a")
    route = resolve_tenant_database_route(
        engine, identity_id="identity-a", tenant_id="tenant-a"
    )

    with pytest.raises(TenantDatabaseAccessError):
        resolve_tenant_database_url(route, secret_resolver=lambda _: url)


def test_secret_reference_is_not_read_for_unknown_or_inactive_membership():
    engine = make_control_engine()
    provision_tenant(engine, tenant_id="tenant-a", tenant_name="Buyer A")
    add_identity_and_membership(engine, tenant_id="tenant-a", identity_id="identity-a")
    with Session(engine) as session, session.begin():
        membership = session.scalar(
            select(TenantMembership).where(
                TenantMembership.tenant_id == "tenant-a",
                TenantMembership.identity_id == "identity-a",
            )
        )
        membership.status = "revoked"

    called = []
    with pytest.raises(TenantDatabaseAccessError):
        resolve_tenant_database_route(
            engine, identity_id="identity-a", tenant_id="tenant-a"
        )
    assert called == []


def test_mysql_tenant_user_cannot_access_another_database_or_control_database():
    admin_url = os.getenv("FRESH_SUPPLY_MYSQL_ADMIN_URL")
    control_url = os.getenv("FRESH_SUPPLY_CONTROL_DATABASE_URL")
    if not admin_url or not control_url:
        pytest.skip("MySQL admin and control-plane URLs are required for the database privilege test.")

    admin_engine = create_database_engine(admin_url)
    suffix = uuid.uuid4().hex[:10]
    db_a, db_b = f"fs_test_a_{suffix}", f"fs_test_b_{suffix}"
    user_a, user_b = f"fsu_a_{suffix}", f"fsu_b_{suffix}"
    password_a, password_b = secrets.token_urlsafe(32), secrets.token_urlsafe(32)

    tenant_engines = []
    try:
        with admin_engine.begin() as connection:
            connection.exec_driver_sql(
                f"CREATE DATABASE `{db_a}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
            )
            connection.exec_driver_sql(
                f"CREATE DATABASE `{db_b}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
            )
            connection.exec_driver_sql(
                f"CREATE USER '{user_a}'@'%' IDENTIFIED BY %s", (password_a,)
            )
            connection.exec_driver_sql(
                f"CREATE USER '{user_b}'@'%' IDENTIFIED BY %s", (password_b,)
            )
            connection.exec_driver_sql(
                f"GRANT ALL PRIVILEGES ON `{db_a}`.* TO '{user_a}'@'%'"
            )
            connection.exec_driver_sql(
                f"GRANT ALL PRIVILEGES ON `{db_b}`.* TO '{user_b}'@'%'"
            )

        admin = admin_engine.url
        tenant_url_a = URL.create(
            "mysql+pymysql", username=user_a, password=password_a,
            host=admin.host, port=admin.port or 3306, database=db_a,
        )
        tenant_url_b = URL.create(
            "mysql+pymysql", username=user_b, password=password_b,
            host=admin.host, port=admin.port or 3306, database=db_b,
        )

        engine_a = create_database_engine(tenant_url_a.render_as_string(hide_password=False))
        tenant_engines.append(engine_a)
        with engine_a.connect() as connection:
            connection.exec_driver_sql("CREATE TABLE tenant_a_only (id INT PRIMARY KEY)")
            connection.exec_driver_sql("INSERT INTO tenant_a_only (id) VALUES (1)")
            assert connection.exec_driver_sql("SELECT id FROM tenant_a_only").scalar_one() == 1

        # The same credentials must fail when the URL points at tenant B.
        wrong_tenant_url = tenant_url_a.set(database=db_b)
        wrong_tenant_engine = create_database_engine(
            wrong_tenant_url.render_as_string(hide_password=False)
        )
        tenant_engines.append(wrong_tenant_engine)
        with pytest.raises(OperationalError):
            with wrong_tenant_engine.connect() as connection:
                connection.exec_driver_sql("SELECT 1")

        # A tenant user must not see the control-plane database either.
        control_base = make_url(control_url)
        control_database = URL.create(
            "mysql+pymysql",
            username=user_a,
            password=password_a,
            host=admin.host,
            port=admin.port or 3306,
            database=control_base.database,
        )
        restricted_control_engine = create_database_engine(
            control_database.render_as_string(hide_password=False)
        )
        tenant_engines.append(restricted_control_engine)
        with pytest.raises(OperationalError):
            with restricted_control_engine.connect() as connection:
                connection.exec_driver_sql("SELECT 1")
    finally:
        for tenant_engine in tenant_engines:
            tenant_engine.dispose()
        drop_tenant_database_for_test(
            admin_engine, database_name=db_a, database_username=user_a
        )
        drop_tenant_database_for_test(
            admin_engine, database_name=db_b, database_username=user_b
        )
        admin_engine.dispose()
