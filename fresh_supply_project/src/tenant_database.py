from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
from typing import Callable
import uuid

from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session

from src.persistence import (
    Tenant,
    TenantDatabaseRegistry,
    TenantMembership,
    UserIdentity,
    create_database_engine,
)


class TenantDatabaseAccessError(RuntimeError):
    """Raised when a tenant database cannot safely be resolved."""


@dataclass(frozen=True)
class TenantDatabaseRoute:
    tenant_id: str
    tenant_name: str
    role: str
    database_name: str
    database_username: str
    connection_secret_ref: str


def resolve_tenant_database_route(
    control_engine,
    *,
    identity_id: str,
    tenant_id: str,
) -> TenantDatabaseRoute:
    """Resolve an active user's tenant membership and database registry entry.

    The tenant ID is accepted only alongside the authenticated identity ID,
    and both are checked against the control plane. No database secret is read
    until membership and registry state have been verified.
    """
    identity_id = str(identity_id).strip()
    tenant_id = str(tenant_id).strip()
    if not identity_id or not tenant_id:
        raise TenantDatabaseAccessError("An authenticated identity and tenant are required.")

    with Session(control_engine) as session:
        row = session.execute(
            select(
                Tenant.tenant_id,
                Tenant.tenant_name,
                TenantMembership.role,
                TenantDatabaseRegistry.database_name,
                TenantDatabaseRegistry.database_username,
                TenantDatabaseRegistry.connection_secret_ref,
                TenantDatabaseRegistry.provisioning_status,
            )
            .join(
                TenantMembership,
                TenantMembership.tenant_id == Tenant.tenant_id,
            )
            .join(
                UserIdentity,
                UserIdentity.identity_id == TenantMembership.identity_id,
            )
            .join(
                TenantDatabaseRegistry,
                TenantDatabaseRegistry.tenant_id == Tenant.tenant_id,
            )
            .where(
                Tenant.tenant_id == tenant_id,
                Tenant.status == "active",
                TenantMembership.identity_id == identity_id,
                TenantMembership.status == "active",
                UserIdentity.status == "active",
                TenantDatabaseRegistry.provisioning_status == "ready",
            )
        ).one_or_none()

    if row is None:
        raise TenantDatabaseAccessError(
            "No active membership and ready database are registered for this user and workspace."
        )
    if row.role not in {"owner", "admin", "procurement_manager", "analyst", "viewer"}:
        raise TenantDatabaseAccessError("The user has an unsupported workspace role.")
    if not row.database_name or not row.database_username or not row.connection_secret_ref:
        raise TenantDatabaseAccessError("The tenant database registry entry is incomplete.")

    return TenantDatabaseRoute(
        tenant_id=row.tenant_id,
        tenant_name=row.tenant_name,
        role=row.role,
        database_name=row.database_name,
        database_username=row.database_username,
        connection_secret_ref=row.connection_secret_ref,
    )


def resolve_tenant_database_url(
    route: TenantDatabaseRoute,
    *,
    secret_resolver: Callable[[str], str | None],
) -> str:
    """Resolve and validate a secret URL against the trusted control registry."""
    connection_url = secret_resolver(route.connection_secret_ref)
    if not connection_url:
        raise TenantDatabaseAccessError(
            f"The connection secret '{route.connection_secret_ref}' is not configured."
        )

    try:
        parsed = make_url(connection_url)
    except Exception as exc:
        raise TenantDatabaseAccessError("The configured tenant database secret is not a valid SQLAlchemy URL.") from exc

    if parsed.get_backend_name() != "mysql":
        raise TenantDatabaseAccessError("Tenant procurement databases must use MySQL.")
    if parsed.database != route.database_name:
        raise TenantDatabaseAccessError("The tenant database URL does not match the control-plane database registry.")
    if parsed.username != route.database_username:
        raise TenantDatabaseAccessError("The tenant database username does not match the control-plane registry.")
    if not parsed.password:
        raise TenantDatabaseAccessError("The tenant database URL is missing its password.")

    return parsed.render_as_string(hide_password=False)


def create_tenant_database_engine(
    control_engine,
    *,
    identity_id: str,
    tenant_id: str,
    secret_resolver: Callable[[str], str | None],
    connect_args: dict | None = None,
):
    """Authorise first, then return a pooled engine for only that tenant DB."""
    route = resolve_tenant_database_route(
        control_engine,
        identity_id=identity_id,
        tenant_id=tenant_id,
    )
    database_url = resolve_tenant_database_url(route, secret_resolver=secret_resolver)
    return create_database_engine(database_url, connect_args=connect_args)



def _tenant_user_creation_sql(database_username: str, *, require_ssl: bool) -> str:
    """Build the parameterized CREATE USER statement for a validated MySQL user."""
    ssl_clause = " REQUIRE SSL" if require_ssl else ""
    # The doubled percent is required by PyMySQL's printf-style DBAPI binding.
    return (
        f"CREATE USER '{database_username}'@'%%' IDENTIFIED BY %s"
        f"{ssl_clause}"
    )


def provision_tenant_database(
    control_engine,
    admin_engine,
    *,
    tenant_id: str,
    database_name: str,
    database_username: str,
    database_password: str,
    connection_secret_ref: str,
    require_ssl: bool = False,
) -> str:
    """Create and migrate a tenant schema, then grant a restricted runtime user.

    Schema creation and migrations use the provisioning-only administrator.
    The runtime user receives only SELECT/INSERT/UPDATE/DELETE privileges.
    The returned URL is intended for a secret store and is never persisted in MySQL.
    """
    tenant_id = str(tenant_id).strip()
    database_name = str(database_name).strip()
    database_username = str(database_username).strip()
    connection_secret_ref = str(connection_secret_ref).strip()

    identifier_pattern = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
    username_pattern = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
    if not tenant_id or len(tenant_id) > 64:
        raise TenantDatabaseAccessError("A valid tenant ID is required.")
    if not identifier_pattern.fullmatch(database_name):
        raise TenantDatabaseAccessError("Database names must use lowercase letters, numbers and underscores.")
    if not username_pattern.fullmatch(database_username):
        raise TenantDatabaseAccessError("MySQL usernames must use lowercase letters, numbers and underscores.")
    if len(database_password) < 24 or not re.fullmatch(r"[A-Za-z0-9_-]+", database_password):
        raise TenantDatabaseAccessError("Use a URL-safe tenant database password of at least 24 characters.")
    if not connection_secret_ref or len(connection_secret_ref) > 255:
        raise TenantDatabaseAccessError("A valid connection secret reference is required.")

    with Session(control_engine) as session:
        tenant = session.get(Tenant, tenant_id)
        existing = session.get(TenantDatabaseRegistry, tenant_id)
        if tenant is None or tenant.status != "active":
            raise TenantDatabaseAccessError("The tenant must exist and be active before its database is provisioned.")
        if existing is not None:
            raise TenantDatabaseAccessError("A tenant database registry entry already exists; use an explicit repair workflow.")

    # Reserve the registry record first. A non-ready record cannot be routed to
    # by the application while provisioning is incomplete.
    with Session(control_engine) as session, session.begin():
        session.add(
            TenantDatabaseRegistry(
                tenant_id=tenant_id,
                database_name=database_name,
                database_username=database_username,
                connection_secret_ref=connection_secret_ref,
                provisioning_status="provisioning",
                created_at=datetime.utcnow(),
            )
        )

    try:
        admin_url = admin_engine.url
        if admin_url.get_backend_name() != "mysql":
            raise TenantDatabaseAccessError("Tenant database provisioning requires a MySQL administrator connection.")

        # Create the tenant schema with the provisioning-only administrator.
        with admin_engine.begin() as connection:
            connection.exec_driver_sql(
                f"CREATE DATABASE `{database_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
            )

        # Apply the tenant schema using the administrator, not the restricted
        # application account. The runtime user is created only after migrations
        # complete and receives data-only privileges.
        migration_url = admin_url.set(database=database_name)
        project_root = Path(__file__).resolve().parents[1]
        migration_config = Config(str(project_root / "alembic_tenant.ini"))
        migration_config.set_main_option(
            "sqlalchemy.url",
            migration_url.render_as_string(hide_password=False).replace("%", "%%"),
        )
        command.upgrade(migration_config, "head")

        with admin_engine.begin() as connection:
            connection.exec_driver_sql(
                _tenant_user_creation_sql(database_username, require_ssl=require_ssl),
                (database_password,),
            )
            connection.exec_driver_sql(
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON `{database_name}`.* "
                f"TO '{database_username}'@'%%'"
            )

        tenant_url = URL.create(
            "mysql+pymysql",
            username=database_username,
            password=database_password,
            host=admin_url.host,
            port=admin_url.port or 3306,
            database=database_name,
            query=dict(admin_url.query),
        )

        with Session(control_engine) as session, session.begin():
            registry = session.get(TenantDatabaseRegistry, tenant_id)
            if registry is None:
                raise TenantDatabaseAccessError("Tenant database registry entry disappeared during provisioning.")
            registry.provisioning_status = "ready"
            registry.provisioned_at = datetime.utcnow()

        return tenant_url.render_as_string(hide_password=False)
    except Exception:
        with Session(control_engine) as session, session.begin():
            registry = session.get(TenantDatabaseRegistry, tenant_id)
            if registry is not None:
                registry.provisioning_status = "failed"
        # Deliberately do not automatically drop a partially migrated database.
        # An operator can inspect and clean it up without risking data loss.
        raise


def drop_tenant_database_for_test(
    admin_engine,
    *,
    database_name: str,
    database_username: str,
) -> None:
    """Test helper only: remove a database/user after isolation integration tests."""
    if not re.fullmatch(r"^[a-z][a-z0-9_]{0,62}$", database_name):
        raise TenantDatabaseAccessError("Invalid test database identifier.")
    if not re.fullmatch(r"^[a-z][a-z0-9_]{0,31}$", database_username):
        raise TenantDatabaseAccessError("Invalid test database username.")
    with admin_engine.begin() as connection:
        connection.exec_driver_sql(f"DROP USER IF EXISTS '{database_username}'@'%%'")
        connection.exec_driver_sql(f"DROP DATABASE IF EXISTS `{database_name}`")
