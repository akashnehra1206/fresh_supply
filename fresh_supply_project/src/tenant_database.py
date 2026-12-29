from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from src.persistence import (
    Tenant,
    TenantDatabaseRegistry,
    TenantMembership,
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
                TenantDatabaseRegistry,
                TenantDatabaseRegistry.tenant_id == Tenant.tenant_id,
            )
            .where(
                Tenant.tenant_id == tenant_id,
                Tenant.status == "active",
                TenantMembership.identity_id == identity_id,
                TenantMembership.status == "active",
                TenantDatabaseRegistry.provisioning_status == "ready",
            )
        ).one_or_none()

    if row is None:
        raise TenantDatabaseAccessError(
            "No active membership and ready database are registered for this workspace."
        )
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
):
    """Authorise first, then return a pooled engine for only that tenant DB."""
    route = resolve_tenant_database_route(
        control_engine,
        identity_id=identity_id,
        tenant_id=tenant_id,
    )
    database_url = resolve_tenant_database_url(route, secret_resolver=secret_resolver)
    return create_database_engine(database_url)
