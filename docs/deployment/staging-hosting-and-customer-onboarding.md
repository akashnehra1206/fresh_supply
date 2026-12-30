# Hosted MySQL staging and customer onboarding

**Decision snapshot: 30 December 2026**

This document prepares the next environment without creating cloud resources or changing the deployed Streamlit app. Streamlit remains the application framework and current hosting choice. The existing Codespaces MySQL 8.4 environment remains the integration-test environment.

## 1. What staging must provide

The first hosted staging environment must:

- Keep the Streamlit application on Streamlit Community Cloud.
- Use MySQL 8.4 (or a provider version proven compatible with the existing migrations).
- Keep the control-plane database separate from each tenant's procurement database.
- Give each tenant a distinct database and a restricted MySQL user.
- Allow Streamlit Community Cloud to reach MySQL over a public TLS connection, or provide an equally secure network bridge.
- Store connection strings and OIDC credentials in Streamlit's server-side secrets, never in Git.
- Use synthetic/anonymised data only until the security and recovery checks pass.

The existing code already resolves tenant membership through the control plane before reading the tenant connection secret. It also checks the database name and MySQL username in that secret against the trusted tenant registry.

## 2. Hosting options checked

| Option | Current documented terms | Fit with current Streamlit hosting |
|---|---|---|
| Oracle MySQL HeatWave Always Free | One Always Free DB system in the tenancy's home region, 50 GiB data/log storage and 50 GiB backup storage. One-day automatic backup retention; no HA or read replicas. | Not directly reachable from the public internet. Oracle documents a compute instance, VPN, bastion or network load balancer as the access path. A public load balancer introduces extra cost and security work. |
| Aiven MySQL Developer | $5/month, 8 GB storage, 1 CPU and 1 GB RAM; always on. Aiven says this tier is for development/testing/personal projects and has no HA or uptime SLA. | Public access and source-IP allowlisting are supported. However, Aiven for MySQL does not enforce TLS for every user by default. We must explicitly require SSL for the application user and configure CA verification in the app before using it. |
| Render self-hosted MySQL | Private service from $7/month plus persistent disk from $0.25/GB/month. MySQL is self-managed; backups and upgrades are our responsibility. | Render private services are only reachable by services on the same Render network. That does not directly fit Streamlit Community Cloud without a separate public network bridge. |

### Current recommendation

Do not provision a database yet.

For the simplest low-cost hosted staging trial, Aiven Developer is the most direct fit, at a documented $5/month. It is a temporary staging/test option only, not a customer-production database. Before connecting Fresh Supply to it, implement and test verified TLS for tenant connections and require SSL on the restricted database user.

The Oracle Always Free route is worth revisiting if a strict $0 requirement outweighs setup complexity. The HeatWave DB endpoint is private, so it is not a direct drop-in replacement for the current Community Cloud connection.

No provider account, database, network endpoint or paid service has been created.

## 3. Streamlit Community Cloud network and secrets

Streamlit documents a set of outbound IP addresses for Community Cloud and warns that the list can change without notice. A remote MySQL provider can use this list as an inbound allowlist, but it must be reviewed periodically. Do not assume the list is permanent.

Streamlit Community Cloud supports server-side app secrets. OIDC is supported through Streamlit's `[auth]` settings. Authentication establishes the user's identity; Fresh Supply's control-plane membership and role checks continue to provide application authorisation.

Before enabling hosted persistence:

- Configure the current Streamlit Community Cloud outbound IP list in the database provider's allowlist.
- Require encrypted MySQL connections.
- Verify the provider CA certificate, server hostname and certificate chain from the Streamlit runtime.
- Keep the MySQL administrator credential in a trusted operator environment only. It must never be placed in Streamlit app secrets.
- Keep the application user limited to the specific tenant database and the required DML permissions.
- Keep the Streamlit demo app disconnected from real customer workspaces until the staging checks are complete.

## 4. TLS is a release blocker

The current `create_database_engine()` function creates a SQLAlchemy engine with connection health checks, but it does not itself add a CA certificate or request certificate/hostname verification. The tenant provisioner creates a restricted DML user, but it does not currently append `REQUIRE SSL` to that user.

This is acceptable for the isolated local/Codespaces test network. It is not sufficient as the hosted-customer security control.

Before the first hosted database connection, implement a configurable TLS policy for MySQL connections and add tests proving that:

1. TLS can be required for hosted environments without breaking the local MySQL 8.4 CI service.
2. The app verifies the provider CA certificate and hostname.
3. The provisioning flow can create tenant users with `REQUIRE SSL` in hosted environments.
4. A plaintext connection is rejected by the hosted tenant database.
5. Tenant connection URLs still match the database name and username in the control-plane registry.

## 5. Customer onboarding workflow already supported by the code

The existing operator scripts provide most of the provisioning flow. They do not send invitation emails automatically.

### Step A: Prepare the control plane

Create the dedicated staging control-plane MySQL database, configure the operator's control-plane URL and apply the control-plane migrations:

```bash
cd fresh_supply_project
alembic upgrade head
```

### Step B: Create a tenant and invitation

Run this from a trusted operator environment:

```bash
python scripts/provision_tenant.py \
  --tenant-id example-retailer \
  --tenant-name "Example Retailer" \
  --invite-email buyer@example.com \
  --role owner
```

The command creates the tenant and a time-limited invitation. It prints the invitation ID; it does not send an email. Share the Streamlit sign-in URL with the invited user separately.

### Step C: Provision the tenant database

Set `FRESH_SUPPLY_MYSQL_ADMIN_URL` only in the trusted operator shell. Then run:

```bash
python scripts/provision_tenant_database.py --tenant-id example-retailer
```

The script creates the tenant database and a distinct restricted MySQL user, applies the tenant migrations, and marks the registry entry ready. It writes the generated connection URL to a one-time file with mode `0600`, outside the repository.

Copy that value into the Streamlit staging app's secrets under the exact secret reference printed by the script. Delete the one-time file after securely storing the secret.

Never add `FRESH_SUPPLY_MYSQL_ADMIN_URL` to the deployed Streamlit app.

### Step D: Configure Streamlit staging

The app needs these top-level secrets (values are examples/placeholders, not usable credentials):

```toml
FRESH_SUPPLY_ENABLE_PERSISTENCE = "true"
FRESH_SUPPLY_AUTH_MODE = "oidc"
FRESH_SUPPLY_CONTROL_DATABASE_URL = "mysql+pymysql://..."
FRESH_SUPPLY_TENANT_DB_URL_EXAMPLE_RETAILER = "mysql+pymysql://..."

[auth]
redirect_uri = "https://<staging-app-host>"
cookie_secret = "<long-random-secret>"
client_id = "<oidc-client-id>"
client_secret = "<oidc-client-secret>"
server_metadata_url = "<oidc-discovery-url>"
```

The tenant secret key must exactly match the registry's `connection_secret_ref`. Configure the OIDC redirect URI with the identity provider and the exact Streamlit staging app URL. Use a separate OIDC client and separate database credentials for staging.

Do not set `FRESH_SUPPLY_AUTH_MODE=development` outside the Codespaces development container.

### Step E: Verify the first customer workspace

Before inviting a real buyer to upload any data:

- Sign in with the invited, verified email address.
- Confirm the invitation is claimed and the expected role is assigned.
- Confirm the tenant resolves only to its own database and connection secret.
- Import synthetic supplier, PO, receipt and inspection data.
- Confirm the data appears in the tenant's Workspace data mode after a fresh app process.
- Confirm a second tenant cannot read the first tenant's records.
- Confirm the application account cannot create tables, grant permissions or access the control-plane database.
- Test backup restoration before using real buyer records.

## 6. Release gates

| Gate | Required evidence |
|---|---|
| Browser E2E | Upload/save/restart/reload test passes against MySQL 8.4 |
| Hosted TLS | CA and hostname verification passes; plaintext is rejected |
| Provisioning | Tenant DB and restricted user are created; user cannot perform DDL or cross-tenant reads |
| OIDC | Invitation claim, verified email and role enforcement pass |
| Isolation | Two separate hosted tenant databases cannot access each other's records |
| Recovery | Backup and restore procedure is tested and documented |
| Staging approval | Owner reviews the provider, region, monthly cost and network exposure before any resource is created |

Until all gates pass, keep real customer data out of the hosted demo and staging system.

## 7. Sources checked

- [Streamlit: Connect to MySQL](https://docs.streamlit.io/develop/tutorials/databases/mysql)
- [Streamlit Community Cloud: Status and outbound IP addresses](https://docs.streamlit.io/deploy/streamlit-community-cloud/status)
- [Streamlit Community Cloud: Secrets management](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)
- [Streamlit: OIDC authentication](https://docs.streamlit.io/develop/concepts/connections/authentication)
- [Oracle: MySQL HeatWave Always Free features and restrictions](https://docs.oracle.com/en-us/iaas/mysql-database/doc/features-mysql-heatwave-service.html)
- [Oracle: Connecting to a DB System](https://docs.oracle.com/en-us/iaas/mysql-database/doc/overview-connecting-db-system.html)
- [Aiven: MySQL free tier retirement and Developer plan](https://aiven.io/free-mysql-database-retired)
- [Aiven: Public access and IP allowlisting](https://aiven.io/docs/platform/howto/public-access-in-vpc) and [restricting network access](https://aiven.io/docs/platform/howto/restrict-access)
- [Aiven: MySQL TLS behavior](https://aiven.io/docs/platform/concepts/cloud-security)
- [Render: MySQL hosting](https://render.com/hosting/mysql) and [private services](https://render.com/docs/private-services)
