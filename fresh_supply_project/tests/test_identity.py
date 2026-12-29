from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.identity import (
    TenantAccessError,
    create_tenant_invitation,
    normalise_oidc_identity,
    provision_tenant,
    resolve_authenticated_access,
    role_can_write,
)
from src.persistence import ControlPlaneBase, TenantInvitation, TenantMembership, UserIdentity


def make_engine():
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    ControlPlaneBase.metadata.create_all(engine)
    return engine


def claims(
    *,
    sub="google-user-001",
    email="buyer@example.com",
    email_verified=True,
    issuer="https://accounts.google.com",
    exp=None,
):
    return {
        "iss": issuer,
        "sub": sub,
        "email": email,
        "email_verified": email_verified,
        "name": "Fresh Supply Buyer",
        "exp": exp or int(datetime.now(timezone.utc).timestamp()) + 3600,
    }


def test_oidc_identity_requires_issuer_subject_and_verified_email():
    identity = normalise_oidc_identity(claims(email=" BUYER@EXAMPLE.COM "))
    assert identity.issuer == "https://accounts.google.com"
    assert identity.subject == "google-user-001"
    assert identity.email == "buyer@example.com"
    assert identity.email_verified is True


@pytest.mark.parametrize(
    "payload",
    [
        {"iss": "", "sub": "sub", "email": "a@example.com", "email_verified": True, "exp": 9999999999},
        {"iss": "issuer", "sub": "", "email": "a@example.com", "email_verified": True, "exp": 9999999999},
        {"iss": "issuer", "sub": "sub", "email": "", "email_verified": True, "exp": 9999999999},
        {"iss": "issuer", "sub": "sub", "email": "a@example.com", "email_verified": False, "exp": 9999999999},
    ],
)
def test_oidc_identity_rejects_incomplete_or_unverified_claims(payload):
    with pytest.raises(TenantAccessError):
        normalise_oidc_identity(payload, now_epoch=1)


def test_oidc_identity_rejects_expired_token():
    with pytest.raises(TenantAccessError, match="expired"):
        normalise_oidc_identity(claims(exp=100), now_epoch=101)


def test_first_login_claims_matching_invitation_and_creates_membership():
    engine = make_engine()
    provision_tenant(engine, tenant_id="tenant-a", tenant_name="Buyer A")
    create_tenant_invitation(
        engine,
        tenant_id="tenant-a",
        email="BUYER@example.com",
        role="procurement_manager",
        invited_by="tenant-owner",
        now=datetime(2026, 12, 1),
    )

    access = resolve_authenticated_access(
        engine,
        claims(exp=int(datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp())),
        now=datetime(2026, 12, 2),
        now_epoch=int(datetime(2026, 12, 2, tzinfo=timezone.utc).timestamp()),
    )

    assert access.email == "buyer@example.com"
    assert len(access.memberships) == 1
    assert access.memberships[0].tenant_id == "tenant-a"
    assert access.memberships[0].tenant_name == "Buyer A"
    assert access.memberships[0].role == "procurement_manager"

    with Session(engine) as session:
        assert session.scalar(select(TenantMembership).where(TenantMembership.tenant_id == "tenant-a")) is not None
        invitation = session.scalar(select(TenantInvitation).where(TenantInvitation.tenant_id == "tenant-a"))
        assert invitation.status == "accepted"
        assert invitation.accepted_identity_id is not None


def test_repeat_login_uses_stable_issuer_subject_and_does_not_duplicate_membership():
    engine = make_engine()
    provision_tenant(engine, tenant_id="tenant-a", tenant_name="Buyer A")
    create_tenant_invitation(
        engine, tenant_id="tenant-a", email="buyer@example.com",
        role="analyst", invited_by="owner",
    )
    first = resolve_authenticated_access(engine, claims())
    second = resolve_authenticated_access(engine, claims(email="new-address@example.com"))

    assert first.memberships[0].membership_id == second.memberships[0].membership_id
    with Session(engine) as session:
        assert len(session.scalars(select(UserIdentity)).all()) == 1
        assert len(session.scalars(select(TenantMembership)).all()) == 1


def test_user_without_invitation_is_authenticated_but_has_no_tenant_access():
    engine = make_engine()
    access = resolve_authenticated_access(engine, claims())
    assert access.memberships == ()
    with Session(engine) as session:
        assert len(session.scalars(select(UserIdentity)).all()) == 1
        assert len(session.scalars(select(TenantMembership)).all()) == 0


def test_one_identity_can_have_multiple_explicit_tenant_memberships():
    engine = make_engine()
    provision_tenant(engine, tenant_id="tenant-a", tenant_name="Buyer A")
    provision_tenant(engine, tenant_id="tenant-b", tenant_name="Buyer B")
    create_tenant_invitation(engine, tenant_id="tenant-a", email="buyer@example.com", role="admin", invited_by="owner")
    create_tenant_invitation(engine, tenant_id="tenant-b", email="buyer@example.com", role="viewer", invited_by="owner")

    access = resolve_authenticated_access(engine, claims())
    memberships = {item.tenant_id: item.role for item in access.memberships}
    assert memberships == {"tenant-a": "admin", "tenant-b": "viewer"}


def test_expired_invitation_is_not_claimed():
    engine = make_engine()
    now = datetime(2026, 12, 1)
    provision_tenant(engine, tenant_id="tenant-a", tenant_name="Buyer A")
    create_tenant_invitation(
        engine, tenant_id="tenant-a", email="buyer@example.com",
        role="viewer", invited_by="owner", expires_in_days=1, now=now,
    )

    access = resolve_authenticated_access(
        engine,
        claims(exp=int(datetime(2026, 12, 10, tzinfo=timezone.utc).timestamp())),
        now=now + timedelta(days=2),
        now_epoch=int((now + timedelta(days=2)).replace(tzinfo=timezone.utc).timestamp()),
    )
    assert access.memberships == ()


def test_invitation_rejects_unknown_tenant_and_invalid_role():
    engine = make_engine()
    with pytest.raises(TenantAccessError, match="does not exist"):
        create_tenant_invitation(
            engine, tenant_id="missing", email="buyer@example.com",
            role="viewer", invited_by="owner",
        )
    provision_tenant(engine, tenant_id="tenant-a", tenant_name="Buyer A")
    with pytest.raises(TenantAccessError, match="Unsupported role"):
        create_tenant_invitation(
            engine, tenant_id="tenant-a", email="buyer@example.com",
            role="superuser", invited_by="owner",
        )


def test_role_permissions_are_explicit():
    assert role_can_write("owner")
    assert role_can_write("admin")
    assert role_can_write("procurement_manager")
    assert not role_can_write("analyst")
    assert not role_can_write("viewer")
