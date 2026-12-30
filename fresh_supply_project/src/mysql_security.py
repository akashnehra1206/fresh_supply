from __future__ import annotations

import ssl
from pathlib import Path
from typing import Any


class MySQLTLSConfigurationError(ValueError):
    """Raised when required MySQL TLS settings are invalid."""


def build_mysql_tls_connect_args(
    *,
    mode: str = "disabled",
    ca_pem: str | None = None,
    ca_path: str | None = None,
) -> dict[str, Any]:
    """Build PyMySQL connect args with certificate and hostname verification.

    `required` mode always creates a verified client SSL context. When a
    provider CA is supplied, it is added as the trust source; otherwise the
    operating system's configured CA bundle is used. The returned SSLContext
    is supported by PyMySQL's `ssl` connection argument.
    """
    normalised_mode = str(mode or "disabled").strip().lower()
    if normalised_mode not in {"disabled", "required"}:
        raise MySQLTLSConfigurationError(
            "FRESH_SUPPLY_MYSQL_TLS_MODE must be 'disabled' or 'required'."
        )

    pem = str(ca_pem).strip() if ca_pem is not None else ""
    path = str(ca_path).strip() if ca_path is not None else ""
    if pem and path:
        raise MySQLTLSConfigurationError(
            "Configure either FRESH_SUPPLY_MYSQL_SSL_CA_PEM or "
            "FRESH_SUPPLY_MYSQL_SSL_CA_PATH, not both."
        )
    if normalised_mode == "disabled":
        if pem or path:
            raise MySQLTLSConfigurationError(
                "A MySQL CA was provided while TLS mode is disabled. Set "
                "FRESH_SUPPLY_MYSQL_TLS_MODE=required."
            )
        return {}

    if path and not Path(path).is_file():
        raise MySQLTLSConfigurationError(
            "The configured MySQL CA certificate path does not exist or is not a file."
        )

    try:
        context = ssl.create_default_context(
            cafile=path or None,
            cadata=pem or None,
        )
    except (OSError, ssl.SSLError, ValueError) as exc:
        raise MySQLTLSConfigurationError(
            "Could not load the configured MySQL CA certificate."
        ) from exc

    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if context.verify_mode != ssl.CERT_REQUIRED or not context.check_hostname:
        raise MySQLTLSConfigurationError(
            "MySQL TLS must verify the server certificate and hostname."
        )

    return {"ssl": context}
