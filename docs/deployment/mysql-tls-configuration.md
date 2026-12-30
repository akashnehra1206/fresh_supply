# Verified TLS for hosted MySQL

Fresh Supply keeps local Codespaces and GitHub Actions MySQL testing compatible with the existing local network. Hosted OIDC workspaces must use verified TLS.

## Streamlit app secrets

Set the following top-level secrets on the hosted Streamlit app:

```toml
FRESH_SUPPLY_MYSQL_TLS_MODE = "required"
FRESH_SUPPLY_MYSQL_SSL_CA_PEM = """-----BEGIN CERTIFICATE-----
<provider CA certificate contents>
-----END CERTIFICATE-----"""
```

Use either `FRESH_SUPPLY_MYSQL_SSL_CA_PEM` or `FRESH_SUPPLY_MYSQL_SSL_CA_PATH`, never both. If the provider uses a CA already trusted by the Streamlit runtime, the CA setting may be omitted. The TLS helper still uses the system trust store and verifies the server hostname.

In OIDC mode the application rejects `FRESH_SUPPLY_MYSQL_TLS_MODE=disabled`. The TLS client context requires a valid certificate chain, checks the host name, and sets TLS 1.2 as the minimum version.

The CA certificate is public trust material, not a database password. Keep it in the secrets/settings system so it can be rotated without code changes.

## Operator provisioning

Set the same values in the trusted operator shell before running either tenant provisioning command:

- `FRESH_SUPPLY_MYSQL_TLS_MODE=required`
- `FRESH_SUPPLY_MYSQL_SSL_CA_PEM` or `FRESH_SUPPLY_MYSQL_SSL_CA_PATH`
- `FRESH_SUPPLY_CONTROL_DATABASE_URL`
- `FRESH_SUPPLY_MYSQL_ADMIN_URL`

The provisioning commands use the verified TLS context for their control-plane/admin connections and Alembic migrations. When TLS mode is required, the tenant runtime user is created with MySQL's `REQUIRE SSL` clause. The MySQL administrator URL remains operator-only and must never be added to Streamlit app secrets.

The tenant database secret URL is still validated against the database name and username stored in the tenant registry. The app attaches the verified TLS context at connection time.

## Local testing

For the disposable MySQL 8.4 Codespaces and GitHub Actions environments, leave TLS mode unset (defaults to `disabled`). This is limited to those isolated development/test services. Never carry that setting into an OIDC staging or production app.

## Verification

The `tests/test_mysql_security.py` unit tests verify:

- disabled mode preserves the existing local MySQL path;
- required mode creates a certificate-verifying, hostname-verifying TLS context;
- TLS 1.2 is the minimum supported protocol;
- conflicting/invalid CA settings are rejected;
- the SQLAlchemy engine passes the TLS context to PyMySQL;
- hosted tenant provisioning adds `REQUIRE SSL` to the restricted database user.

A real hosted-provider handshake and certificate-chain check remains a staging release gate. Do not treat the unit tests as proof that a specific provider endpoint is configured correctly.
