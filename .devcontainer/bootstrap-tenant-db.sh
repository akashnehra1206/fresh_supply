#!/usr/bin/env bash
set -euo pipefail

: "${MYSQL_ROOT_PASSWORD:?MYSQL_ROOT_PASSWORD must be set}"
: "${FRESH_SUPPLY_DEV_TENANT_DB_PASSWORD:?FRESH_SUPPLY_DEV_TENANT_DB_PASSWORD must be set}"

# Development-only bootstrap. The application service never receives the root
# credential. This disposable dev-only account can run Alembic DDL on its one
# local tenant database; never reuse it for a customer or hosted environment.
mysql --protocol=tcp --host=mysql --user=root --password="${MYSQL_ROOT_PASSWORD}" <<SQL
CREATE DATABASE IF NOT EXISTS \`fresh_supply_tenant_codespaces\`
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE USER IF NOT EXISTS 'fresh_supply_tenant_user'@'%'
  IDENTIFIED BY '${FRESH_SUPPLY_DEV_TENANT_DB_PASSWORD}';
ALTER USER 'fresh_supply_tenant_user'@'%'
  IDENTIFIED BY '${FRESH_SUPPLY_DEV_TENANT_DB_PASSWORD}';

GRANT ALL PRIVILEGES ON \`fresh_supply_tenant_codespaces\`.*
  TO 'fresh_supply_tenant_user'@'%';
FLUSH PRIVILEGES;
SQL

echo "Fresh Supply Codespaces tenant database and disposable development user are ready."
