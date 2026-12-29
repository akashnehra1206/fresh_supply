"""Add tenant database registry and Codespaces development membership.

Revision ID: 20261229_0003
Revises: 20261229_0002
"""
from datetime import datetime

from alembic import op
import sqlalchemy as sa


revision = "20261229_0003"
down_revision = "20261229_0002"
branch_labels = None
depends_on = None


CODESPACES_IDENTITY_ID = "00000000-0000-0000-0000-000000000001"
CODESPACES_MEMBERSHIP_ID = "00000000-0000-0000-0000-000000000002"


def upgrade() -> None:
    op.create_table(
        "tenant_database_registry",
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("database_name", sa.String(length=64), nullable=False),
        sa.Column("database_username", sa.String(length=32), nullable=False),
        sa.Column("connection_secret_ref", sa.String(length=255), nullable=False),
        sa.Column("provisioning_status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("provisioned_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.tenant_id"],
            name="fk_tenant_database_registry_tenant",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("tenant_id"),
        sa.UniqueConstraint("database_name", name="uq_tenant_database_name"),
        sa.UniqueConstraint("database_username", name="uq_tenant_database_username"),
        sa.UniqueConstraint("connection_secret_ref", name="uq_tenant_database_secret_ref"),
    )

    connection = op.get_bind()
    now = datetime.utcnow()
    connection.execute(
        sa.text(
            "INSERT INTO tenant_database_registry "
            "(tenant_id, database_name, database_username, connection_secret_ref, provisioning_status, created_at, provisioned_at) "
            "VALUES (:tenant_id, :database_name, :database_username, :secret_ref, :status, :created_at, :provisioned_at)"
        ),
        {
            "tenant_id": "codespaces-development",
            "database_name": "fresh_supply_tenant_codespaces",
            "database_username": "fresh_supply_tenant_user",
            "secret_ref": "FRESH_SUPPLY_TENANT_DB_URL_CODESPACES_DEVELOPMENT",
            "status": "ready",
            "created_at": now,
            "provisioned_at": now,
        },
    )

    connection.execute(
        sa.text(
            "INSERT INTO user_identities "
            "(identity_id, issuer, subject, email, display_name, email_verified, status, created_at, last_login_at) "
            "VALUES (:identity_id, :issuer, :subject, :email, :display_name, :email_verified, :status, :created_at, :last_login_at)"
        ),
        {
            "identity_id": CODESPACES_IDENTITY_ID,
            "issuer": "urn:fresh-supply:codespaces",
            "subject": "codespaces-user",
            "email": "codespaces@example.invalid",
            "display_name": "Codespaces Development User",
            "email_verified": True,
            "status": "active",
            "created_at": now,
            "last_login_at": now,
        },
    )

    connection.execute(
        sa.text(
            "INSERT INTO tenant_memberships "
            "(membership_id, tenant_id, identity_id, role, status, joined_at) "
            "VALUES (:membership_id, :tenant_id, :identity_id, :role, :status, :joined_at)"
        ),
        {
            "membership_id": CODESPACES_MEMBERSHIP_ID,
            "tenant_id": "codespaces-development",
            "identity_id": CODESPACES_IDENTITY_ID,
            "role": "owner",
            "status": "active",
            "joined_at": now,
        },
    )


def downgrade() -> None:
    op.drop_table("tenant_database_registry")
    connection = op.get_bind()
    connection.execute(
        sa.text("DELETE FROM tenant_memberships WHERE membership_id = :membership_id"),
        {"membership_id": CODESPACES_MEMBERSHIP_ID},
    )
    connection.execute(
        sa.text("DELETE FROM user_identities WHERE identity_id = :identity_id"),
        {"identity_id": CODESPACES_IDENTITY_ID},
    )
