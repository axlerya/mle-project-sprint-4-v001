"""Интерфейсы (порты), которые сценарии требуют от внешнего мира.

Порты объявлены во внутреннем слое, а реализуются в `service.adapters`:
сценарии не знают, что офлайн-данные лежат в parquet и S3, а онлайн-
события в SQL-базе.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from service.domain import TrackInfo


class OfflineRecommendations(Protocol):
    """Офлайн-рекомендации, рассчитанные заранее."""

    def personal(self, user_id: int) -> list[int]:
        """Персональные рекомендации по убыванию релевантности.

        Returns:
            Пустой список, если для пользователя их нет.
        """
        ...

    def popular(self) -> list[int]:
        """Топ популярных треков по убыванию популярности."""
        ...


class SimilarTracks(Protocol):
    """Похожие треки (i2i)."""

    def similar(self, track_id: int, k: int) -> list[tuple[int, float]]:
        """До k похожих треков с оценкой близости, по её убыванию."""
        ...


class TrackCatalog(Protocol):
    """Справочник треков."""

    def exists(self, track_id: int) -> bool:
        """Есть ли трек в каталоге."""
        ...

    def describe(self, track_ids: Sequence[int]) -> dict[int, TrackInfo]:
        """Исполнитель и название для известных треков."""
        ...


class EventRepository(Protocol):
    """Онлайн-история прослушиваний."""

    def add(self, user_id: int, track_id: int) -> None:
        """Сохраняет прослушивание."""
        ...

    def recent_tracks(self, user_id: int, limit: int) -> list[int]:
        """Последние прослушанные треки, самые свежие первыми."""
        ...

    def clear(self, user_id: int) -> int:
        """Удаляет онлайн-историю пользователя.

        Returns:
            Число удалённых событий.
        """
        ...
