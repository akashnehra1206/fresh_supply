from __future__ import annotations

import argparse
import hashlib
import os
import re
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.persistence import create_database_engine, get_control_database_url
from src.mysql_security import build_mysql_tls_connect_args
from src.tenant_database import provision_tenant_database


def safe_slug(value: str, maximum: int = 16) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    if not slug:
        raise ValueError("tenant_id must contain at least one letter or number.")
    suffix = hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]
    return f"{slug[:maximum].rstrip('_')}_{suffix}"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create a dedicated MySQL database and restricted user for an existing Fresh Supply tenant."
    )
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument(
        "--secret-output-file",
        default=None,
        help="Write the one-time connection secret to a 0600 file outside the repository.",
    )
    args = parser.parse_args()

    control_url = get_control_database_url()
    admin_url = os.getenv("FRESH_SUPPLY_MYSQL_ADMIN_URL")
    if not control_url:
        parser.error("Set FRESH_SUPPLY_CONTROL_DATABASE_URL before provisioning.")
    if not admin_url:
        parser.error("Set FRESH_SUPPLY_MYSQL_ADMIN_URL to a provisioning-only MySQL administrator URL.")

    tls_mode = os.getenv("FRESH_SUPPLY_MYSQL_TLS_MODE", "disabled").strip().lower()
    try:
        connect_args = build_mysql_tls_connect_args(
            mode=tls_mode,
            ca_pem=os.getenv("FRESH_SUPPLY_MYSQL_SSL_CA_PEM"),
            ca_path=os.getenv("FRESH_SUPPLY_MYSQL_SSL_CA_PATH"),
        )
    except ValueError as exc:
        parser.error(str(exc))
    require_ssl = tls_mode == "required"

    slug = safe_slug(args.tenant_id)
    database_name = f"fs_tenant_{slug}"
    database_username = f"fsu_{slug}"
    secret_ref = "FRESH_SUPPLY_TENANT_DB_URL_" + re.sub(
        r"[^A-Z0-9]+", "_", args.tenant_id.upper()
    ).strip("_")
    if len(secret_ref) > 255:
        parser.error("The tenant ID is too long to form a secret reference.")

    output_path = Path(
        args.secret_output_file or f"/tmp/fresh-supply-{slug}-tenant-secret.env"
    ).expanduser().resolve()
    repository_root = Path(__file__).resolve().parents[2]
    if repository_root in output_path.parents:
        parser.error("The secret output file must be outside the repository.")
    if output_path.exists():
        parser.error(f"Secret output file already exists: {output_path}")

    password = secrets.token_urlsafe(36)
    control_engine = create_database_engine(control_url, connect_args=connect_args)
    admin_engine = create_database_engine(admin_url, connect_args=connect_args)
    try:
        connection_url = provision_tenant_database(
            control_engine,
            admin_engine,
            tenant_id=args.tenant_id,
            database_name=database_name,
            database_username=database_username,
            database_password=password,
            connection_secret_ref=secret_ref,
            require_ssl=require_ssl,
        )
    finally:
        control_engine.dispose()
        admin_engine.dispose()

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(output_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{secret_ref}={connection_url}\n")
    except Exception:
        output_path.unlink(missing_ok=True)
        raise

    print(f"Tenant database created and migrated: {database_name}")
    print(f"Restricted MySQL user: {database_username}")
    print(f"Tenant MySQL user requires TLS: {'yes' if require_ssl else 'no'}")
    print("Registry status: ready")
    print(f"Connection secret reference: {secret_ref}")
    print(f"One-time secret file (permissions 0600): {output_path}")
    print("Copy its value into Codespaces or Streamlit secrets under the exact reference name.")
    print("Do not commit or share the secret file. Delete it after securely storing the value.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
