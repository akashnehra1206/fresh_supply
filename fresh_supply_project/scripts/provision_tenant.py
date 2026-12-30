from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.identity import create_tenant_invitation, provision_tenant
from src.persistence import create_database_engine, get_database_url
from src.mysql_security import build_mysql_tls_connect_args


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Provision a Fresh Supply tenant and invite its first user."
    )
    parser.add_argument("--tenant-id", required=True, help="Stable tenant identifier, e.g. acme-retail")
    parser.add_argument("--tenant-name", required=True, help="Customer/workspace display name")
    parser.add_argument("--invite-email", required=True, help="Verified email address to invite")
    parser.add_argument(
        "--role",
        default="owner",
        choices=["owner", "admin", "procurement_manager", "analyst", "viewer"],
        help="Initial membership role (default: owner)",
    )
    parser.add_argument(
        "--invited-by",
        default="platform-operator",
        help="Operator identifier recorded in the invitation audit fields",
    )
    parser.add_argument("--expires-in-days", type=int, default=7, choices=range(1, 31))
    args = parser.parse_args()

    database_url = get_database_url()
    if not database_url:
        parser.error(
            "Set FRESH_SUPPLY_DATABASE_URL or DB_HOST, DB_NAME, DB_USER and DB_PASSWORD."
        )

    tls_mode = os.getenv("FRESH_SUPPLY_MYSQL_TLS_MODE", "disabled").strip().lower()
    try:
        connect_args = build_mysql_tls_connect_args(
            mode=tls_mode,
            ca_pem=os.getenv("FRESH_SUPPLY_MYSQL_SSL_CA_PEM"),
            ca_path=os.getenv("FRESH_SUPPLY_MYSQL_SSL_CA_PATH"),
        )
    except ValueError as exc:
        parser.error(str(exc))

    engine = create_database_engine(database_url, connect_args=connect_args)
    try:
        provision_tenant(
            engine,
            tenant_id=args.tenant_id,
            tenant_name=args.tenant_name,
        )
        invitation_id = create_tenant_invitation(
            engine,
            tenant_id=args.tenant_id,
            email=args.invite_email,
            role=args.role,
            invited_by=args.invited_by,
            expires_in_days=args.expires_in_days,
        )
    finally:
        engine.dispose()

    print(f"Tenant provisioned: {args.tenant_id}")
    print(f"Invitation created for: {args.invite_email.strip().casefold()}")
    print(f"Role: {args.role}")
    print(f"Invitation ID: {invitation_id}")
    print("No email is sent automatically. Share the app sign-in URL with the user.")
    print("The invited user must sign in with the same verified email address.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
