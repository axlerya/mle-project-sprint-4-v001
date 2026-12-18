"""Настройки сервиса из переменных окружения."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from src.config import KEY_DATA, KEY_RECS, ROOT
from service.use_cases import BlendSettings

DEFAULT_DB_PATH = ROOT / "data" / "service" / "events.db"
DEFAULT_DB_URL = f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"


def _int_env(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


@dataclass(frozen=True)
class ServiceSettings:
    """Все настройки сервиса в одном месте.

    Attributes:
        events_db_url: SQLAlchemy URL базы онлайн-событий.
        run_migrations: Применять ли миграции Alembic при старте.
        key_recommendations: Ключ итоговых офлайн-рекомендаций в S3.
        key_top_popular: Ключ топа популярных в S3.
        key_similar: Ключ похожих треков в S3.
        key_items: Ключ справочника треков в S3.
        default_k: Размер выдачи по умолчанию.
        max_k: Максимальный размер выдачи.
        blend: Параметры смешивания.
    """

    events_db_url: str = DEFAULT_DB_URL
    run_migrations: bool = True
    key_recommendations: str = KEY_RECS + "recommendations.parquet"
    key_top_popular: str = KEY_RECS + "top_popular.parquet"
    key_similar: str = KEY_RECS + "similar.parquet"
    key_items: str = KEY_DATA + "items.parquet"
    default_k: int = 10
    max_k: int = 100
    blend: BlendSettings = field(default_factory=BlendSettings)

    @classmethod
    def from_env(cls) -> ServiceSettings:
        """Читает настройки из окружения, остальное по умолчанию."""
        return cls(
            events_db_url=os.environ.get("EVENTS_DB_URL", DEFAULT_DB_URL),
            run_migrations=os.environ.get("RUN_MIGRATIONS", "1") != "0",
            default_k=_int_env("DEFAULT_K", 10),
            max_k=_int_env("MAX_K", 100),
            blend=BlendSettings(
                online_tracks=_int_env("ONLINE_TRACKS", 3),
                similar_per_track=_int_env("SIMILAR_PER_TRACK", 10),
                history_limit=_int_env("HISTORY_LIMIT", 1000),
            ),
        )
