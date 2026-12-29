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
| Production and staging database | Google Managed MySQL (provider to be selected later) for MySQL | Managed MySQL databases |
| Database administration | MySQL client / SQLTools | Develop and inspect the disposable MySQL database from Codespaces; use a managed browser console if a hosted database is selected later |
| Secrets | Google Secret Manager | Runtime credentials and API keys |
| Logs and operations | Cloud Logging and Monitoring | Application logs, metrics and alerts |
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

Credential values must live in Secret Manager, not in Git, source files, Streamlit session state, or Postman shared examples. The application should use a least-privilege Cloud Run service identity.

## Application architecture

- Streamlit remains the primary application framework and user interface.
- Keep the existing Streamlit Community Cloud production deployment on `main` unchanged.
- Develop new functionality in Codespaces and validate it through GitHub Actions. Do not create a second cloud-hosted app unless a concrete testing need justifies it.
- Business logic and database access live in reusable service/repository modules, not directly in Streamlit page rendering code.
- Streamlit accesses the data layer through tenant-aware service functions. All authenticated user and tenant checks must happen before a database connection is selected.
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

- Configure Codespaces with Python, MySQL client, SQLTools and a disposable MySQL development service.
- Document how to run Streamlit, the API and tests in Codespaces.
- Keep all development secrets out of the repository.

### Phase 2: persistence model and migrations

- Add SQLAlchemy models and Alembic migrations.
- Implement control-plane and per-tenant database schemas.
- Add database constraints, indexes, transactional imports and migration tests against MySQL 8.4.
- Test tenant database credentials cannot access another tenant's database.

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
- No production data is used in Codespaces or tests.
- No production deployment or merge to `main` is authorised by this plan.
- The identity provider and budget must be agreed before live cloud provisioning.
- This architecture is a proposed implementation plan, not evidence that authentication, tenant isolation, or cloud infrastructure already exists.
