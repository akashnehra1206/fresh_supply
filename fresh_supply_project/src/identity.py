from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.persistence import Tenant, TenantInvitation, TenantMembership, UserIdentity


ALLOWED_ROLES = {"owner", "admin", "procurement_manager", "analyst", "viewer"}
WRITE_ROLES = {"owner", "admin", "procurement_manager"}


class TenantAccessError(RuntimeError):
    """Raised when an authenticated identity is not entitled to tenant access."""


@dataclass(frozen=True)
class OidcIdentity:
    issuer: str
    subject: str
    email: str
    display_name: str | None
    email_verified: bool
    expires_at_epoch: int


@dataclass(frozen=True)
class TenantAccess:
    tenant_id: str
    tenant_name: str
    membership_id: str
    role: str


@dataclass(frozen=True)
class AuthenticatedAccess:
    identity_id: str
    email: str
    display_name: str | None
    memberships: tuple[TenantAccess, ...]


def normalise_oidc_identity(
    claims: Mapping[str, Any],
    *,
    now_epoch: int | None = None,
) -> OidcIdentity:
    """Validate the minimum OIDC claims needed to identify an invited user.

    Streamlit validates the OIDC response and exposes claims via st.user.
    This function additionally checks the fields required by the application,
    including an explicit verified email and an unexpired identity token.
    """
    issuer = str(claims.get("iss") or "").strip()
    subject = str(claims.get("sub") or "").strip()
    email = str(claims.get("email") or "").strip().casefold()
    display_name = str(claims.get("name") or "").strip() or None
    verified_raw = claims.get("email_verified")
    email_verified = verified_raw is True or str(verified_raw).casefold() == "true"

    if not issuer or not subject or not email:
        raise TenantAccessError("The identity provider did not return issuer, subject and email claims.")
    if len(issuer) > 255 or len(subject) > 255 or len(email) > 254:
        raise TenantAccessError("The identity provider returned a claim that exceeds the supported length.")
    if not email_verified:
        raise TenantAccessError("Your identity provider must verify your email address before access is granted.")

    try:
        expires_at = int(claims.get("exp"))
    except (TypeError, ValueError):
        raise TenantAccessError("The identity token is missing a valid expiry time.") from None

    current_epoch = now_epoch if now_epoch is not None else int(datetime.now(timezone.utc).timestamp())
    if expires_at <= current_epoch:
        raise TenantAccessError("Your sign-in has expired. Please sign in again.")

    return OidcIdentity(
        issuer=issuer,
        subject=subject,
        email=email,
        display_name=display_name,
        email_verified=True,
        expires_at_epoch=expires_at,
    )


def provision_tenant(
    engine,
    *,
    tenant_id: str,
    tenant_name: str,
) -> None:
    """Create or reactivate a tenant. Intended for an operator-only CLI."""
    tenant_id = str(tenant_id).strip()
    tenant_name = str(tenant_name).strip()
    if not tenant_id or len(tenant_id) > 64 or not tenant_name or len(tenant_name) > 255:
        raise TenantAccessError("Tenant ID and name are required and must fit the supported lengths.")

    with Session(engine) as session, session.begin():
        tenant = session.get(Tenant, tenant_id)
        if tenant is None:
            session.add(Tenant(tenant_id=tenant_id, tenant_name=tenant_name, status="active"))
        else:
            tenant.tenant_name = tenant_name
            tenant.status = "active"


def create_tenant_invitation(
    engine,
    *,
    tenant_id: str,
    email: str,
    role: str,
    invited_by: str,
    expires_in_days: int = 7,
    now: datetime | None = None,
) -> str:
    """Create an email-bound, expiring invitation. No self-service sign-up."""
    tenant_id = str(tenant_id).strip()
    email_normalized = str(email).strip().casefold()
    role = str(role).strip().lower()
    invited_by = str(invited_by).strip()

    if not tenant_id or len(tenant_id) > 64:
        raise TenantAccessError("A valid tenant ID is required.")
    if not email_normalized or len(email_normalized) > 254 or "@" not in email_normalized:
        raise TenantAccessError("A valid invitation email address is required.")
    if role not in ALLOWED_ROLES:
        raise TenantAccessError(f"Unsupported role. Choose one of: {', '.join(sorted(ALLOWED_ROLES))}.")
    if not invited_by:
        raise TenantAccessError("invited_by is required for the audit trail.")
    if not 1 <= int(expires_in_days) <= 30:
        raise TenantAccessError("Invitation expiry must be between 1 and 30 days.")

    current = now or datetime.utcnow()
    invitation_id = str(uuid.uuid4())
    with Session(engine) as session, session.begin():
        tenant = session.get(Tenant, tenant_id)
        if tenant is None or tenant.status != "active":
            raise TenantAccessError("The target tenant does not exist or is not active.")

        pending = session.scalars(
            select(TenantInvitation).where(
                TenantInvitation.tenant_id == tenant_id,
                TenantInvitation.email_normalized == email_normalized,
                TenantInvitation.status == "pending",
            )
        ).all()
        for item in pending:
            item.status = "superseded"

        session.add(
            TenantInvitation(
                invitation_id=invitation_id,
                tenant_id=tenant_id,
                email_normalized=email_normalized,
                role=role,
                status="pending",
                invited_by=invited_by[:128],
                created_at=current,
                expires_at=current + timedelta(days=int(expires_in_days)),
            )
        )
    return invitation_id


def resolve_authenticated_access(
    engine,
    claims: Mapping[str, Any],
    *,
    now: datetime | None = None,
    now_epoch: int | None = None,
) -> AuthenticatedAccess:
    """Resolve an OIDC user to the active tenant memberships they were invited to.

    The external issuer+subject pair is the stable identity key; email is used
    only to claim an invitation after the identity provider marks it verified.
    No browser-supplied tenant ID is accepted by this function.
    """
    identity_claims = normalise_oidc_identity(claims, now_epoch=now_epoch)
    current = now or datetime.utcnow()

    with Session(engine) as session, session.begin():
        identity = session.scalar(
            select(UserIdentity).where(
                UserIdentity.issuer == identity_claims.issuer,
                UserIdentity.subject == identity_claims.subject,
            )
        )
        if identity is None:
            identity = UserIdentity(
                identity_id=str(uuid.uuid4()),
                issuer=identity_claims.issuer,
                subject=identity_claims.subject,
                email=identity_claims.email,
                display_name=identity_claims.display_name,
                email_verified=True,
                status="active",
                created_at=current,
                last_login_at=current,
            )
            session.add(identity)
            session.flush()
        elif identity.status != "active":
            raise TenantAccessError("Your Fresh Supply account is disabled.")
        else:
            identity.email = identity_claims.email
            identity.display_name = identity_claims.display_name
            identity.email_verified = True
            identity.last_login_at = current

        pending_invitations = session.scalars(
            select(TenantInvitation).where(
                TenantInvitation.email_normalized == identity_claims.email,
                TenantInvitation.status == "pending",
                TenantInvitation.expires_at > current,
            )
        ).all()

        for invitation in pending_invitations:
            tenant = session.get(Tenant, invitation.tenant_id)
            if tenant is None or tenant.status != "active":
                continue
            membership = session.scalar(
                select(TenantMembership).where(
                    TenantMembership.tenant_id == invitation.tenant_id,
                    TenantMembership.identity_id == identity.identity_id,
                )
            )
            if membership is None:
                session.add(
                    TenantMembership(
                        membership_id=str(uuid.uuid4()),
                        tenant_id=invitation.tenant_id,
                        identity_id=identity.identity_id,
                        role=invitation.role,
                        status="active",
                        joined_at=current,
                    )
                )
            else:
                membership.role = invitation.role
                membership.status = "active"
            invitation.status = "accepted"
            invitation.accepted_at = current
            invitation.accepted_identity_id = identity.identity_id

        session.flush()
        rows = session.execute(
            select(
                TenantMembership.tenant_id,
                Tenant.name if False else Tenant.tenant_name,
                TenantMembership.membership_id,
                TenantMembership.role,
            )
            .join(Tenant, Tenant.tenant_id == TenantMembership.tenant_id)
            .where(
                TenantMembership.identity_id == identity.identity_id,
                TenantMembership.status == "active",
                Tenant.status == "active",
            )
            .order_by(Tenant.tenant_name)
        ).all()

        memberships = tuple(
            TenantAccess(
                tenant_id=row.tenant_id,
                tenant_name=row.tenant_name,
                membership_id=row.membership_id,
                role=row.role,
            )
            for row in rows
            if row.role in ALLOWED_ROLES
        )

        return AuthenticatedAccess(
            identity_id=identity.identity_id,
            email=identity.email,
            display_name=identity.display_name,
            memberships=memberships,
        )


def role_can_write(role: str) -> bool:
    return str(role).strip().lower() in WRITE_ROLES
