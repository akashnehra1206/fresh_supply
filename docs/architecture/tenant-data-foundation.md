# Fresh Supply: Tenant Data Foundation

## Status

Proposed architecture for the next product-development phase. This document does not provision cloud resources or change the production deployment.

## Goals

- Keep development, testing, staging, and production cloud-hosted.
- Use MySQL, building on the team's existing experience.
- Persist procurement records instead of keeping imports only in Streamlit session state.
- Prevent one customer's users and services from reading another customer's procurement data.
- Separate the user interface, application/API layer, and persistence layer.
- Keep deployment and infrastructure changes behind pull-request and test gates.

## Recommended platform

| Concern | Recommended service | Responsibility |
|---|---|---|
| Source control and CI | GitHub | Branches, PRs, reviews, Actions, issue tracking |
| Cloud development workstation | GitHub Codespaces | Browser-based VS Code, terminal, Python and tests |
| Application runtime | Streamlit | Keep the existing Streamlit application as the primary UI and application entry point |
| Development database | MySQL 8.4 Docker service in Codespaces | Disposable development database with a persistent Codespaces volume |
| Database administration | MySQL client / SQLTools | Develop and inspect the disposable MySQL database from Codespaces; use a managed browser console if a hosted database is selected later |
| Development secrets | Codespaces environment variables | Non-production MySQL credentials only; hosted secrets manager is a later decision |
| Development operations | GitHub Actions and Streamlit logs | CI results and application diagnostics |
| API contract | Deferred | Introduce FastAPI and OpenAPI only when external clients or integrations require a separate API |
| API testing | Postman web (when API exists) | Maintain API collections once a separate API is justified |

The current Streamlit Community Cloud deployment from `main` remains the production application. Do not migrate hosting unless a concrete requirement justifies it and the user explicitly approves the change.

## Database and tenant isolation decision

Use MySQL as the relational database engine. Use SQLAlchemy 2 for application access and Alembic for schema migrations.

MySQL does not offer native row-level security comparable to PostgreSQL RLS. Do not rely on a `tenant_id` filter alone as the security boundary.

For the initial commercial design, use:

1. A control-plane database containing tenant registry, external identity mapping, tenant membership/roles, and the tenant database/secret references.
2. A separate logical MySQL database for each tenant on the managed MySQL instance.
3. A separate restricted MySQL user for each tenant, granted access only to that tenant's database.
4. Authentication and membership resolution before selecting a tenant database. Never trust a tenant ID supplied by the browser without checking the authenticated user's membership.
5. Tenant-specific database connection pools, created only after the user's tenant membership is verified.
6. Automated migrations applied to the control database and then to each tenant database.

This is database-level logical isolation on a shared MySQL instance, not physical instance isolation. Customers who later require stronger separation can be moved to dedicated MySQL instances.

## Current development implementation

The current feature branch implements the persistence foundation, not the complete commercial tenant-security model:

- A single disposable MySQL 8.4 database is started by the Codespaces Docker Compose configuration.
- The app's persistence is enabled only when `FRESH_SUPPLY_ENABLE_PERSISTENCE=true`, a database URL is configured, and a server-side `FRESH_SUPPLY_TENANT_ID` is present.
- The Codespaces tenant key is fixed to `codespaces-development`; there is no tenant picker in the UI.
- Procurement tables use tenant-scoped composite primary and foreign keys. The repository functions include the tenant key in every query.
- Imports run in one transaction, are idempotent for the same data fingerprint, and create an import-batch and audit event.
- Alembic applies schema migrations when the Codespace starts. GitHub Actions separately creates a MySQL 8.4 service, applies the migration and runs integration tests.
- The UI can save and reload supplier, PO, receipt and inspection records, plus append-only market-price observations. The derived real supplier performance is still shown in the Data & Reports workspace only; it has not replaced the synthetic model in other workspaces.

**Security boundary:** the current shared development database and fixed tenant key are for synthetic or anonymised test data only. Tenant ID filtering in application code is not sufficient to isolate commercial customers. Before customer data is used, implement authentication, a control-plane tenant registry, separate tenant databases and restricted database users, tenant provisioning, and negative cross-tenant access tests. None of those production controls is claimed to be complete here.

Real credentials must never live in Git, source files, Streamlit session state, or Postman shared examples. The Codespaces database password is a disposable development-only value. A hosted secrets manager and runtime service identity will be selected only if a hosted database is introduced.

## Application architecture

- Streamlit remains the primary application framework and user interface.
- Keep the existing Streamlit Community Cloud production deployment on `main` unchanged.
- Develop new functionality in Codespaces and validate it through GitHub Actions. Do not create a second cloud-hosted app unless a concrete testing need justifies it.
- Business logic and database access live in reusable service/repository modules, not directly in Streamlit page rendering code.
- Streamlit accesses the data layer through reusable persistence functions. In the current development slice, a fixed tenant key comes only from the server-side environment. This is not user authentication or production tenant isolation.
- A separate FastAPI service, OpenAPI contract and Postman collection are deferred until external API consumers or integrations make them necessary.
- Import operations run transactionally, carry an import-batch identifier, validate linked records, and record who imported the data and when.

## Core data domains

### Control-plane database

- tenants
- identities (external identity-provider subject IDs, not passwords)
- tenant_memberships and roles
- tenant_database_registry (database name and Secret Manager reference)
- tenant provisioning and migration status
- platform audit events

### Per-tenant procurement database

- suppliers
- purchase_orders and purchase_order_lines
- goods_receipts
- quality_inspections
- market_price_observations
- import_batches and import_row_errors
- tenant audit events

Retain the linked-record model already introduced in `src/real_data.py`: purchase orders may have multiple receipts, and receipts may have multiple inspections. Do not collapse partial deliveries into a single row.

## Environments

Keep separate resources and credentials for:

- development: synthetic/test data only
- staging: anonymised pilot data only
- production: customer data, enabled only after security and operational sign-off

Do not copy production customer data into Codespaces, tests, Postman examples, or staging.

## Delivery sequence

### Phase 0: completed baseline

- Create `develop` and protect `main` and `develop`.
- Establish feature-branch PR flow and GitHub Actions checks.
- Integrate the linked real-procurement import foundation into `develop`.
- Verify post-merge compile and pytest checks.

### Phase 1: cloud development environment

- [x] Configure Codespaces with Python, MySQL client, SQLTools and a disposable MySQL 8.4 development service.
- [x] Keep Streamlit as the application entry point and automatically apply local Alembic migrations when Codespaces starts.
- [x] Keep development-only credentials in Codespaces environment configuration, not application source.
- [ ] Add a browser SQL client connection guide and end-to-end operator runbook.

### Phase 2: persistence model and migrations

- [x] Add SQLAlchemy models and the initial Alembic migration for suppliers, purchase orders, receipts, inspections, market-price observations, import batches and import audit events.
- [x] Add tenant-scoped composite keys, foreign keys, transactional imports and duplicate-import detection.
- [x] Add MySQL 8.4 CI integration tests for persistence, partial deliveries, idempotency and tenant-key scoping.
- [ ] Implement the control-plane tenant registry, separate per-tenant databases and restricted database users.
- [ ] Test that one tenant's database credentials cannot access another tenant's database.

### Phase 3: identity and tenant access

- Select and configure an identity provider.
- Validate access tokens in FastAPI.
- Resolve user membership and role from the control plane.
- Create tenant database provisioning and restricted-user creation workflows.
- Add negative tests for cross-tenant access attempts.

### Phase 4: API and integration testing

- Add FastAPI routes for core procurement entities and imports.
- Publish OpenAPI from the code.
- Maintain Postman collections for development and staging.
- Add API contract, authorization, validation and end-to-end tests.

### Phase 5: connect Fresh Supply workspaces

- Replace session-only real-data previews with persistent tenant data.
- Drive Supplier Evaluation, Smart Sourcing, Risk Intelligence, Executive Dashboard and Reports from the active tenant's records.
- Keep synthetic demo mode isolated and clearly labelled.

### Phase 6: optional hosted staging (only when needed)

- Keep development local to Codespaces with the disposable MySQL container until persistent hosted testing is required.
- If a staging environment becomes necessary, compare free-tier MySQL hosting options and a managed service against actual availability, backup, security and cost requirements.
- Keep Streamlit as the application framework. Continue using Streamlit Community Cloud for the existing production app unless an explicitly approved requirement calls for a hosting change.
- Configure secrets, backups, monitoring and alerts for any hosted database before using customer data.
- Validate backup restoration and tenant isolation before a pilot.

### Phase 7: production readiness

- Complete security review, privacy and retention policy, performance tests, restore drills and incident runbooks.
- Obtain explicit approval before any production migration or change to `main`.
- Keep the existing production Streamlit app untouched until that approval.

## Decision gates and non-goals

- No paid Google Cloud resources are created as part of this feature branch.
- No production data is used in Codespaces or tests. The current persistence UI is explicitly a development workspace, not a customer-isolated service.
- No production deployment or merge to `main` is authorised by this plan.
- The identity provider and budget must be agreed before live cloud provisioning.
- This architecture is a proposed implementation plan, not evidence that authentication, tenant isolation, or cloud infrastructure already exists.
