from __future__ import annotations

import os
import secrets
import sys
import uuid
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, select
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.identity import provision_tenant
from src.persistence import (
    ControlPlaneBase,
    Tenant,
    Tenant,
    TenantDatabaseRegistry,
    TenantMembership,
    UserIdentity,
    create_database_engine,
    load_procurement_tables,
    save_procurement_import,
)
from src.tenant_database import (
    TenantDatabaseAccessError,
    drop_tenant_database_for_test,
    provision_tenant_database,
    provision_tenant_database,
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


def test_disabled_identity_cannot_resolve_a_tenant_database():
    engine = make_control_engine()
    provision_tenant(engine, tenant_id="tenant-a", tenant_name="Buyer A")
    add_identity_and_membership(engine, tenant_id="tenant-a", identity_id="identity-a")
    with Session(engine) as session, session.begin():
        identity = session.get(UserIdentity, "identity-a")
        identity.status = "disabled"

    with pytest.raises(TenantDatabaseAccessError, match="No active membership"):
        resolve_tenant_database_route(
            engine, identity_id="identity-a", tenant_id="tenant-a"
        )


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


def test_operator_provisioned_database_supports_runtime_dml_but_not_ddl():
    admin_url = os.getenv("FRESH_SUPPLY_MYSQL_ADMIN_URL")
    control_url = os.getenv("FRESH_SUPPLY_CONTROL_DATABASE_URL")
    if not admin_url or not control_url:
        pytest.skip("MySQL admin and control-plane URLs are required for provisioning integration tests.")

    control_engine = create_database_engine(control_url)
    admin_engine = create_database_engine(admin_url)
    suffix = uuid.uuid4().hex[:12]
    tenant_id = f"provision-test-{suffix}"
    identity_id = str(uuid.uuid4())
    database_name = f"fs_tenant_{suffix}"
    database_username = f"fsu_{suffix}"
    database_password = secrets.token_urlsafe(32)
    secret_ref = f"FRESH_SUPPLY_TEST_TENANT_URL_{suffix.upper()}"
    tenant_engine = None

    try:
        provision_tenant(control_engine, tenant_id=tenant_id, tenant_name="Provisioning integration test")
        with Session(control_engine) as session, session.begin():
            session.add(
                UserIdentity(
                    identity_id=identity_id,
                    issuer="https://accounts.example.test",
                    subject=f"subject-{identity_id}",
                    email=f"{identity_id}@example.test",
                    display_name="Provisioning Test User",
                    email_verified=True,
                    status="active",
                    created_at=datetime.utcnow(),
                )
            )
            session.flush()
            session.add(
                TenantMembership(
                    membership_id=str(uuid.uuid4()),
                    tenant_id=tenant_id,
                    identity_id=identity_id,
                    role="owner",
                    status="active",
                    joined_at=datetime.utcnow(),
                )
            )

        connection_url = provision_tenant_database(
            control_engine,
            admin_engine,
            tenant_id=tenant_id,
            database_name=database_name,
            database_username=database_username,
            database_password=database_password,
            connection_secret_ref=secret_ref,
        )
        route = resolve_tenant_database_route(
            control_engine, identity_id=identity_id, tenant_id=tenant_id
        )
        resolved_url = resolve_tenant_database_url(
            route,
            secret_resolver=lambda key: connection_url if key == secret_ref else None,
        )
        tenant_engine = create_database_engine(resolved_url)

        suppliers = pd.DataFrame([{
            "supplier_id": "SUP-ISO-1", "supplier_name": "Isolated Tenant Farms",
            "country": "India", "state": "Uttar Pradesh", "district": "Agra", "city": "Agra",
        }])
        purchase_orders = pd.DataFrame([{
            "purchase_order_id": "PO-ISO-1", "po_line_id": "1", "supplier_id": "SUP-ISO-1",
            "category": "Vegetables", "product": "Tomatoes", "order_date": "2026-12-01",
            "promised_delivery_date": "2026-12-04", "quantity_ordered": 100,
            "unit_price": 30, "currency": "INR", "unit": "kg",
        }])
        receipts = pd.DataFrame(columns=[
            "receipt_id", "purchase_order_id", "po_line_id", "receipt_date", "quantity_received",
        ])
        inspections = pd.DataFrame(columns=[
            "inspection_id", "receipt_id", "inspection_date", "quantity_inspected",
            "quantity_accepted", "quantity_rejected", "grade", "defect_notes",
        ])
        saved = save_procurement_import(
            tenant_engine,
            tenant_id=tenant_id,
            tables={
                "suppliers": suppliers,
                "purchase_orders": purchase_orders,
                "goods_receipts": receipts,
                "quality_inspections": inspections,
            },
            created_by=identity_id,
        )
        assert saved["created"] is True
        loaded = load_procurement_tables(tenant_engine, tenant_id=tenant_id)
        assert loaded["suppliers"].iloc[0]["supplier_name"] == "Isolated Tenant Farms"

        # The application account may read and write data but cannot change schema.
        with pytest.raises(OperationalError):
            with tenant_engine.begin() as connection:
                connection.exec_driver_sql("CREATE TABLE forbidden_ddl (id INT PRIMARY KEY)")

        # The tenant credential cannot connect to the control-plane database.
        control_base = make_url(control_url)
        restricted_control_url = URL.create(
            "mysql+pymysql",
            username=database_username,
            password=database_password,
            host=admin_engine.url.host,
            port=admin_engine.url.port or 3306,
            database=control_base.database,
        )
        restricted_control_engine = create_database_engine(
            restricted_control_url.render_as_string(hide_password=False)
        )
        try:
            with pytest.raises(OperationalError):
                with restricted_control_engine.connect() as connection:
                    connection.exec_driver_sql("SELECT 1")
        finally:
            restricted_control_engine.dispose()
    finally:
        if tenant_engine is not None:
            tenant_engine.dispose()
        drop_tenant_database_for_test(
            admin_engine, database_name=database_name, database_username=database_username
        )
        with Session(control_engine) as session, session.begin():
            session.execute(
                delete(TenantDatabaseRegistry).where(TenantDatabaseRegistry.tenant_id == tenant_id)
            )
            session.execute(
                delete(TenantMembership).where(TenantMembership.tenant_id == tenant_id)
            )
            session.execute(
                delete(UserIdentity).where(UserIdentity.identity_id == identity_id)
            )
            session.execute(
                delete(Tenant).where(Tenant.tenant_id == tenant_id)
            )
        control_engine.dispose()
        admin_engine.dispose()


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
                f"CREATE USER '{user_a}'@'%' IDENTIFIED BY '{password_a}'"
            )
            connection.exec_driver_sql(
                f"CREATE USER '{user_b}'@'%' IDENTIFIED BY '{password_b}'"
            )
            connection.exec_driver_sql(
                f"CREATE TABLE `{db_a}`.tenant_a_only (id INT PRIMARY KEY)"
            )
            connection.exec_driver_sql(
                f"CREATE TABLE `{db_b}`.tenant_b_only (id INT PRIMARY KEY)"
            )
            connection.exec_driver_sql(
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON `{db_a}`.* TO '{user_a}'@'%'"
            )
            connection.exec_driver_sql(
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON `{db_b}`.* TO '{user_b}'@'%'"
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


def test_provisioning_creates_migrated_database_and_dml_only_runtime_user():
    admin_url = os.getenv("FRESH_SUPPLY_MYSQL_ADMIN_URL")
    control_url = os.getenv("FRESH_SUPPLY_CONTROL_DATABASE_URL")
    if not admin_url or not control_url:
        pytest.skip("MySQL admin and control-plane URLs are required for provisioning integration tests.")

    admin_engine = create_database_engine(admin_url)
    control_engine = create_database_engine(control_url)
    suffix = uuid.uuid4().hex[:10]
    tenant_id = f"provision-{suffix}"
    database_name = f"fs_prov_{suffix}"
    database_username = f"fsu_prov_{suffix}"
    secret_ref = f"FRESH_SUPPLY_TEST_TENANT_URL_{suffix.upper()}"
    database_password = secrets.token_urlsafe(32)
    tenant_engine = None

    try:
        provision_tenant(control_engine, tenant_id=tenant_id, tenant_name="Provisioned Tenant")

        connection_url = provision_tenant_database(
            control_engine,
            admin_engine,
            tenant_id=tenant_id,
            database_name=database_name,
            database_username=database_username,
            database_password=database_password,
            connection_secret_ref=secret_ref,
        )

        with Session(control_engine) as session, session.begin():
            session.add(
                UserIdentity(
                    identity_id=f"user-{suffix}",
                    issuer="https://accounts.example.test",
                    subject=f"provisioned-{suffix}",
                    email=f"provisioned-{suffix}@example.test",
                    display_name="Provisioned Tenant Owner",
                    email_verified=True,
                    status="active",
                    created_at=datetime.utcnow(),
                )
            )
            session.add(
                TenantMembership(
                    membership_id=str(uuid.uuid4()),
                    tenant_id=tenant_id,
                    identity_id=f"user-{suffix}",
                    role="owner",
                    status="active",
                    joined_at=datetime.utcnow(),
                )
            )

        route = resolve_tenant_database_route(
            control_engine,
            identity_id=f"user-{suffix}",
            tenant_id=tenant_id,
        )
        assert route.database_name == database_name
        assert route.database_username == database_username
        assert route.connection_secret_ref == secret_ref

        resolved_url = resolve_tenant_database_url(
            route,
            secret_resolver=lambda reference: connection_url if reference == secret_ref else None,
        )
        tenant_engine = create_database_engine(resolved_url)
        with tenant_engine.connect() as connection:
            # Tenant schema migrations have been applied and can be queried.
            table_names = set(
                connection.exec_driver_sql("SHOW TABLES").scalars().all()
            )
            assert {"import_batches", "suppliers", "purchase_orders", "goods_receipts", "quality_inspections"}.issubset(table_names)
            # Runtime credentials cannot perform schema DDL.
            with pytest.raises(OperationalError):
                connection.exec_driver_sql(
                    "CREATE TABLE should_not_be_created (id INT PRIMARY KEY)"
                )

        # The same runtime user cannot connect to the control-plane database.
        control_base = make_url(control_url)
        restricted_control_url = URL.create(
            "mysql+pymysql",
            username=database_username,
            password=database_password,
            host=admin_engine.url.host,
            port=admin_engine.url.port or 3306,
            database=control_base.database,
        )
        restricted_control_engine = create_database_engine(
            restricted_control_url.render_as_string(hide_password=False)
        )
        try:
            with pytest.raises(OperationalError):
                with restricted_control_engine.connect() as connection:
                    connection.exec_driver_sql("SELECT 1")
        finally:
            restricted_control_engine.dispose()

    finally:
        if tenant_engine is not None:
            tenant_engine.dispose()
        drop_tenant_database_for_test(
            admin_engine,
            database_name=database_name,
            database_username=database_username,
        )
        with Session(control_engine) as session, session.begin():
            registry = session.get(TenantDatabaseRegistry, tenant_id)
            if registry is not None:
                session.delete(registry)
            memberships = session.scalars(
                select(TenantMembership).where(TenantMembership.tenant_id == tenant_id)
            ).all()
            for membership in memberships:
                session.delete(membership)
            identity = session.get(UserIdentity, f"user-{suffix}")
            if identity is not None:
                session.delete(identity)
            tenant = session.get(Tenant, tenant_id)
            if tenant is not None:
                session.delete(tenant)
        admin_engine.dispose()
        control_engine.dispose()
