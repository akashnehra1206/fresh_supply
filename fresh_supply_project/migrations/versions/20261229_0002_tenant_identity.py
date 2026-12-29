"""Add tenant registry, OIDC identities, invitations, and memberships.

Revision ID: 20261229_0002
Revises: 20261229_0001
"""
from datetime import datetime

from alembic import op
import sqlalchemy as sa


revision = "20261229_0002"
down_revision = "20261229_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("tenant_name", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id"),
    )

    connection = op.get_bind()
    now = datetime.utcnow()
    connection.execute(
        sa.text(
            "INSERT INTO tenants (tenant_id, tenant_name, status, created_at) "
            "VALUES (:tenant_id, :tenant_name, :status, :created_at)"
        ),
        {
            "tenant_id": "codespaces-development",
            "tenant_name": "Fresh Supply Codespaces Development",
            "status": "active",
            "created_at": now,
        },
    )

    # Preserve any tenant IDs already present in a persistent development DB
    # before adding the registry foreign key.
    existing_tenant_ids = connection.execute(
        sa.text("SELECT DISTINCT tenant_id FROM import_batches")
    ).scalars().all()
    for tenant_id in existing_tenant_ids:
        if tenant_id == "codespaces-development":
            continue
        connection.execute(
            sa.text(
                "INSERT INTO tenants (tenant_id, tenant_name, status, created_at) "
                "VALUES (:tenant_id, :tenant_name, :status, :created_at)"
            ),
            {
                "tenant_id": tenant_id,
                "tenant_name": f"Imported tenant {tenant_id}",
                "status": "active",
                "created_at": now,
            },
        )

    op.create_foreign_key(
        "fk_import_batches_tenant",
        "import_batches",
        "tenants",
        ["tenant_id"],
        ["tenant_id"],
        ondelete="RESTRICT",
    )

    op.create_table(
        "user_identities",
        sa.Column("identity_id", sa.String(length=36), nullable=False),
        sa.Column("issuer", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=True),
        sa.Column("email_verified", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_login_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("identity_id"),
        sa.UniqueConstraint("issuer", "subject", name="uq_user_identity_issuer_subject"),
    )
    op.create_index("ix_user_identity_email", "user_identities", ["email"], unique=False)

    op.create_table(
        "tenant_memberships",
        sa.Column("membership_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("identity_id", sa.String(length=36), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("joined_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"], name="fk_memberships_tenant"),
        sa.ForeignKeyConstraint(["identity_id"], ["user_identities.identity_id"], name="fk_memberships_identity"),
        sa.PrimaryKeyConstraint("membership_id"),
        sa.UniqueConstraint("tenant_id", "identity_id", name="uq_tenant_membership_identity"),
    )
    op.create_index(
        "ix_memberships_identity_status",
        "tenant_memberships",
        ["identity_id", "status"],
        unique=False,
    )

    op.create_table(
        "tenant_invitations",
        sa.Column("invitation_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("email_normalized", sa.String(length=254), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("invited_by", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(), nullable=True),
        sa.Column("accepted_identity_id", sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"], name="fk_invitations_tenant"),
        sa.ForeignKeyConstraint(["accepted_identity_id"], ["user_identities.identity_id"], name="fk_invitations_identity"),
        sa.PrimaryKeyConstraint("invitation_id"),
    )
    op.create_index(
        "ix_invitations_email_status",
        "tenant_invitations",
        ["email_normalized", "status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_invitations_email_status", table_name="tenant_invitations")
    op.drop_table("tenant_invitations")
    op.drop_index("ix_memberships_identity_status", table_name="tenant_memberships")
    op.drop_table("tenant_memberships")
    op.drop_index("ix_user_identity_email", table_name="user_identities")
    op.drop_table("user_identities")
    op.drop_constraint("fk_import_batches_tenant", "import_batches", type_="foreignkey")
    op.drop_table("tenants")
