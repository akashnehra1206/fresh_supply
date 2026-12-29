# MySQL database-per-tenant isolation

## Purpose

Move procurement records out of the shared MySQL schema and into a separate logical MySQL database for each customer. Keep identity, tenant registry, invitations and memberships in a control-plane database.

This is the next security milestone before confidential pilot data is accepted. It is not a cloud deployment and does not change Streamlit hosting.

## Target layout

```text
Streamlit Community Cloud (eventual hosted configuration)
        |
        | Streamlit OIDC identity
        v
Control-plane MySQL database
  - tenants
  - user_identities
  - tenant_memberships
  - tenant_invitations
  - tenant_database_registry (database name, restricted DB username, secret reference)
        |
        | Verify issuer + subject + active membership
        | Resolve database registry and secret reference
        v
Tenant-specific MySQL database
  - import_batches
  - suppliers
  - purchase_orders
  - goods_receipts
  - quality_inspections
  - market_price_observations
  - audit_events
```

## Isolation contract

For each tenant:

1. Create a distinct database name.
2. Create a distinct MySQL username.
3. Grant that username privileges only on that tenant database.
4. Store only the database name, username and secret reference in the control plane. Never store the DB password in MySQL.
5. Resolve the connection secret only after the authenticated identity has been mapped to an active tenant membership.
6. Use a tenant-specific SQLAlchemy engine/pool.
7. The tenant database connection must not have privileges on the control database or any other tenant database.

A shared MySQL server is acceptable for the first deployment. This provides logical database/user isolation, not physical instance isolation. Customers requiring dedicated infrastructure can later be moved to separate MySQL instances.

## Database separation

### Control plane

The control-plane metadata should be owned by `ControlPlaneBase` and migrated separately. Tables:
- `tenants`
- `user_identities`
- `tenant_memberships`
- `tenant_invitations`
- `tenant_database_registry`

Only the control-plane DB credentials can read/write these tables.

### Tenant procurement data

Tenant data should be owned by `TenantDataBase` and migrated with a separate Alembic configuration. Tables:
- `import_batches`
- `suppliers`
- `purchase_orders`
- `goods_receipts`
- `quality_inspections`
- `market_price_observations`
- `audit_events`

The tenant database keeps a `tenant_id` column as a secondary invariant and for audit/export metadata, but tenant isolation is enforced primarily by separate database credentials.

Cross-database foreign keys are not used. A tenant database cannot reference a control-plane table. Tenant ID is validated by the application against the authenticated control-plane membership before obtaining the tenant connection.

## Connection and secret resolution

The registry contains:
- `tenant_id`
- `database_name`
- `database_username`
- `connection_secret_ref`
- `provisioning_status`
- created/provisioned timestamps

The secret reference resolves to a complete SQLAlchemy connection URL. The resolver supports:
- Codespaces development secrets/environment variables for testing.
- Streamlit secrets for the current Streamlit-hosted deployment when configured.
- A managed secret store later, without changing data-access code.

The resolver must never accept an arbitrary secret key from browser state. The key is read from the server-side registry after membership verification.

## Provisioning

A privileged operator-only command will:
1. Validate tenant ID and database identifiers against a strict allow-list.
2. Create the tenant database.
3. Create a unique restricted MySQL user.
4. Grant privileges only on that tenant database.
5. Apply tenant migrations using the restricted user.
6. Register database name, username and secret reference in the control plane.
7. Output the secret reference that the operator must configure in the environment's secret store.

The database administrator URL is only for provisioning and migrations. It must never be used by the Streamlit request path.

## Application request flow

1. Streamlit OIDC authenticates the user.
2. Fresh Supply resolves issuer + subject to an active identity.
3. The user chooses only from active tenant memberships returned by the control plane.
4. Fresh Supply loads that tenant's database registry entry.
5. The server resolves the connection URL from the trusted registry secret reference.
6. A tenant-specific engine is obtained.
7. The procurement repository uses that tenant engine. It does not accept tenant identifiers from uploads or query parameters as a substitute for access control.

Codespaces development mode may use a single fixed development tenant, but must go through the same database registry and restricted tenant DB user. It may not use the MySQL root account for normal application queries.

## Migration strategy

- Keep the current Alembic history as a control-plane migration history, then remove procurement tables from control-plane usage.
- Introduce a separate `alembic_tenant.ini` and `tenant_migrations/` history for tenant procurement schemas.
- The tenant migration environment imports only `TenantDataBase.metadata`.
- New tenants are provisioned with the tenant migration head.
- Existing Codespaces development data is disposable and may be re-seeded for the new schema. Do not silently copy or drop customer data.
- Migration tests start a fresh MySQL 8.4 server, apply control migrations, provision at least two isolated tenant databases/users, apply tenant migrations, and verify cross-database access is denied.

## Required tests

- Authenticated identity without membership cannot resolve a tenant engine.
- Membership in tenant A resolves only A's secret reference/database.
- Same supplier IDs in tenants A and B remain independent.
- Tenant A DB user can read/write A and cannot access B or control-plane tables.
- Tenant B DB user can read/write B and cannot access A or control-plane tables.
- Database provisioning rejects unsafe identifiers and duplicate registry entries.
- Failed tenant migration marks provisioning as failed and does not publish an active registry record.
- Revoked membership prevents new tenant engine resolution.
- Existing import idempotency and transactional behavior still pass against tenant-specific databases.

## Delivery gates

- All code remains on `feature/tenant-database-isolation`.
- MySQL 8.4 integration tests must pass in GitHub Actions.
- A PR targets `develop` only after feature-level checks pass.
- No paid resources are provisioned.
- No confidential customer data is used in Codespaces or CI.
- No merge to `main` or Streamlit production deployment is authorised.
