from __future__ import annotations

from logging.config import fileConfig
import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from src.mysql_security import build_mysql_tls_connect_args

from src.persistence import TenantDataBase

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = TenantDataBase.metadata

configured_url = config.get_main_option("sqlalchemy.url")
placeholder_url = "mysql+pymysql://tenant_user:replace_me@localhost:3306/tenant_db"
if not configured_url or configured_url == placeholder_url:
    tenant_database_url = os.getenv("FRESH_SUPPLY_TENANT_MIGRATION_DATABASE_URL")
    if tenant_database_url:
        config.set_main_option("sqlalchemy.url", tenant_database_url.replace("%", "%%"))


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connect_args = build_mysql_tls_connect_args(
        mode=os.getenv("FRESH_SUPPLY_MYSQL_TLS_MODE", "disabled"),
        ca_pem=os.getenv("FRESH_SUPPLY_MYSQL_SSL_CA_PEM"),
        ca_path=os.getenv("FRESH_SUPPLY_MYSQL_SSL_CA_PATH"),
    )
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        pool_pre_ping=True,
        connect_args=connect_args,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
