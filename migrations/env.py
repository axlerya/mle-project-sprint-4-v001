"""Окружение Alembic для базы онлайн-событий сервиса рекомендаций."""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from service.adapters.sql_events import Base, make_engine
from service.settings import DEFAULT_DB_URL

config = context.config

if config.config_file_name is not None and config.attributes.get(
    "configure_logger", True
):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# Модели, которые видит autogenerate.
target_metadata = Base.metadata


def _database_url() -> str:
    """URL: из конфига (его ставит сервис), из окружения или по умолчанию."""
    return (
        config.get_main_option("sqlalchemy.url")
        or os.environ.get("EVENTS_DB_URL")
        or DEFAULT_DB_URL
    )


def _configure_kwargs(url: str) -> dict:
    return {
        "target_metadata": target_metadata,
        "compare_type": True,
        "compare_server_default": True,
        # SQLite не умеет большинство ALTER: batch-режим пересоздаёт таблицу.
        "render_as_batch": url.startswith("sqlite"),
    }


def run_migrations_offline() -> None:
    """Генерирует SQL без подключения к базе (`--sql`)."""
    url = _database_url()
    context.configure(
        url=url,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        **_configure_kwargs(url),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Применяет миграции к базе."""
    url = _database_url()
    if url.startswith("sqlite"):
        connectable = make_engine(url)
    else:
        section = config.get_section(config.config_ini_section, {})
        section["sqlalchemy.url"] = url
        connectable = engine_from_config(
            section, prefix="sqlalchemy.", poolclass=pool.NullPool,
        )
    with connectable.connect() as connection:
        context.configure(connection=connection, **_configure_kwargs(url))
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
