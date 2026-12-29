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

The current feature branch implements a development persistence layer and an initial identity-to-tenant authorisation layer:

- A disposable MySQL 8.4 database is started by the Codespaces Docker Compose configuration.
- SQLAlchemy models and Alembic migrations cover tenants, OIDC identities, tenant invitations, memberships, suppliers, purchase orders, goods receipts, quality inspections, market-price observations, import batches and audit events.
- Procurement imports are transactionally persisted and idempotent for identical content fingerprints. Batch metadata and import audit events are retained.
- GitHub Actions creates a MySQL 8.4 service, applies all Alembic migrations, and runs database integration tests.
- Streamlit remains the only application framework and runtime. Native Streamlit OIDC authentication is optional and is enabled with `FRESH_SUPPLY_AUTH_MODE=oidc` plus secrets. Codespaces explicitly uses `FRESH_SUPPLY_AUTH_MODE=development`, a fixed `codespaces-development` tenant and a fixed development actor.
- In OIDC mode, Fresh Supply checks `iss`, `sub`, `email`, `email_verified` and token `exp` claims. A verified email can claim a pending invitation. Tenant selection is limited to active memberships returned from MySQL; the browser cannot supply an arbitrary tenant ID.
- The operator-only `scripts/provision_tenant.py` command creates a tenant and an expiring invitation. There is no public self-registration.
- Owners, admins and procurement managers can upload and save supplier procurement data. Analysts and viewers are read-only for procurement imports.
- The UI can save and reload suppliers, PO lines, receipts, inspections and market-price observations. Real supplier performance remains in Data & Reports and does not yet replace the synthetic model in other workspaces.

**Tenant isolation implementation in this feature branch:**

- The control-plane database holds tenants, OIDC identities, invitations, memberships, and a registry of each tenant's database name, MySQL username, connection-secret reference, and provisioning status.
- Procurement tables use a separate `TenantDataBase` metadata set and a dedicated Alembic migration location. They are installed into one logical MySQL database per tenant.
- The Streamlit app first validates the authenticated identity and active membership against the control plane. Only then does it look up a ready tenant database route and resolve that route's server-side secret reference.
- The resolved connection URL must match the database name and username stored in the control-plane registry. The browser cannot supply a connection URL or arbitrary tenant database.
- The operator provisioning workflow creates the tenant database and runs migrations with a provisioning-only MySQL administrator. The tenant runtime user receives only SELECT, INSERT, UPDATE, and DELETE grants on that tenant database.
- GitHub Actions includes a MySQL integration test that checks tenant credentials cannot connect to another tenant database or the control-plane database. A separate test exercises the operator provisioning flow and verifies the runtime account cannot perform DDL.
- Codespaces has a disposable, single-tenant bootstrap account with schema-management rights only on its local development database. This is not the production privilege model.

This is logical database isolation on one MySQL server, not physical instance isolation. The control-plane database remains shared by design. Before confidential customer data is accepted, the deployment must use managed secret storage, private network access, backups, restore drills, and an approved security review. The feature branch itself does not provision any paid or hosted service and does not change the Streamlit Community Cloud deployment.

Codespaces credentials are disposable development-only values. Never commit customer credentials, OIDC secrets, or production database URLs.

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
- [x] Implement the control-plane tenant database registry and separate per-tenant MySQL database routing.
- [x] Provision tenant schemas with an administrator account and data-only runtime users.
- [x] Add MySQL tests for cross-tenant and control-plane database access denial.
- [ ] Complete hosted secret-store integration and security review before accepting confidential customer data.

### Phase 3: identity and tenant access

- [x] Use Streamlit's native OIDC login and validate issuer, subject, verified email and token expiry.
- [x] Resolve active user membership and role from the MySQL control plane.
- [x] Provision tenant databases and restricted runtime users through an operator-only CLI.
- [x] Route procurement access only after membership and database-registry checks.
- [x] Add negative tests for cross-tenant and control-plane access attempts.
- [ ] Move tenant connection references into a hosted secret manager before a hosted customer pilot.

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


## Real procurement workspace integration

The Streamlit UI now offers a data-source selector for an authenticated tenant when saved procurement records exist:

- **Demo dataset** continues to use the original synthetic 120-supplier universe and illustrative modules.
- **Workspace data** loads the active tenant's saved suppliers, purchase orders, goods receipts and quality inspections from its tenant-specific MySQL database.

Workspace data currently drives the Executive Dashboard and Supplier Evaluation workspaces (Supplier Directory, Supplier 360°, Smart Scorecard and Supplier Comparison). Data & Reports remains the import and audit-history entry point.

### Evidence-aware six-dimension scoring

The existing six configurable dimensions and weights are retained. Actual supplier/product records populate only:
- Quality: accepted quantity divided by inspected quantity.
- Delivery: on-time received quantity divided by total received quantity.
- Price competitiveness: a relative historical PO price indicator within a like-for-like category/product/currency/unit peer group.

Financial stability, sustainability and certifications remain null until a verified input source is connected. Risk remains unassessed and is not derived from the transaction scorecard.

The score denominator is renormalised over dimensions for which evidence exists. Each row includes:
- `score_coverage_pct`: share of configured scorecard weight backed by observed values.
- `score_dimension_count`: number of supported dimensions.
- `score_status`: full coverage, provisional partial evidence, or insufficient evidence.

Only rows with at least 50% score coverage are ranked. Below-threshold rows remain visible and unranked. The initial threshold is a product policy to be validated during a buyer pilot.

### Module gating

In Workspace data mode, AI Procurement Advisor, Smart Sourcing, Risk Intelligence, Predictive Risk Lab, Sustainable Sourcing and Reports Centre are gated with an explanation of the missing data requirements. They remain available with labelled synthetic data in Demo dataset mode. This prevents a real customer record from being combined with invented ESG, capacity, financial, certificate, cold-chain or risk values.

The real-data loader is tenant-scoped and cached for 30 seconds. Successful procurement imports invalidate that cache so the dashboard refreshes immediately after saving. No data is copied between tenants or into the shared demo supplier CSV.
