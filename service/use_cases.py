"""Сценарии сервиса: по одному классу на операцию.

Сценарии принимают и возвращают простые структуры данных и работают
только через порты из `service.ports`.
"""

from __future__ import annotations

from dataclasses import dataclass

from service.domain import (
    Recommendation,
    Source,
    TrackInfo,
    blend,
    merge_online,
    song_identity,
    unique_in_order,
)
from service.ports import (
    EventRepository,
    OfflineRecommendations,
    SimilarTracks,
    TrackCatalog,
)


class UnknownTrackError(LookupError):
    """Трека нет в каталоге."""

    def __init__(self, track_id: int) -> None:
        super().__init__(f"track {track_id} is not in the catalog")
        self.track_id = track_id


@dataclass(frozen=True)
class BlendSettings:
    """Параметры смешивания.

    Attributes:
        online_tracks: Сколько последних онлайн-треков брать для поиска
            похожих.
        similar_per_track: Сколько похожих брать на каждый такой трек.
        history_limit: Сколько последних онлайн-событий исключать из
            выдачи как уже прослушанные.
    """

    online_tracks: int = 3
    similar_per_track: int = 10
    history_limit: int = 1000


@dataclass(frozen=True)
class RecommendationsResult:
    """Ответ сценария получения рекомендаций."""

    user_id: int
    has_personal: bool
    online_history: list[int]
    items: list[Recommendation]
    tracks: dict[int, TrackInfo]


class GetRecommendations:
    """Рекомендации с учётом онлайн-истории пользователя."""

    def __init__(
        self,
        offline: OfflineRecommendations,
        similar: SimilarTracks,
        catalog: TrackCatalog,
        events: EventRepository,
        settings: BlendSettings,
    ) -> None:
        self._offline = offline
        self._similar = similar
        self._catalog = catalog
        self._events = events
        self._settings = settings

    def execute(self, user_id: int, k: int) -> RecommendationsResult:
        """Смешивает онлайн- и офлайн-рекомендации для пользователя.

        Args:
            user_id: Идентификатор пользователя.
            k: Сколько рекомендаций вернуть.

        Returns:
            Выдача с источником каждой рекомендации.
        """
        history = unique_in_order(
            self._events.recent_tracks(user_id, self._settings.history_limit)
        )
        online = merge_online(
            self._similar.similar(track_id, self._settings.similar_per_track)
            for track_id in history[: self._settings.online_tracks]
        )
        personal = self._offline.personal(user_id)
        if personal:
            offline, offline_source = personal, Source.OFFLINE_PERSONAL
        else:
            offline, offline_source = (
                self._offline.popular(),
                Source.OFFLINE_POPULAR,
            )
        # Описания нужны и для ответа, и чтобы не советовать другой релиз
        # уже прослушанной песни.
        tracks = self._catalog.describe(
            unique_in_order([*history, *online, *offline])
        )
        items = blend(
            online, offline, offline_source, history, k,
            identity=song_identity(tracks),
        )
        return RecommendationsResult(
            user_id=user_id,
            has_personal=bool(personal),
            online_history=history,
            items=items,
            tracks={r.track_id: tracks[r.track_id]
                    for r in items if r.track_id in tracks},
        )


class AddEvent:
    """Запись онлайн-прослушивания."""

    def __init__(
        self, catalog: TrackCatalog, events: EventRepository,
    ) -> None:
        self._catalog = catalog
        self._events = events

    def execute(self, user_id: int, track_id: int) -> None:
        """Сохраняет прослушивание трека пользователем.

        Raises:
            UnknownTrackError: Если трека нет в каталоге.
        """
        if not self._catalog.exists(track_id):
            raise UnknownTrackError(track_id)
        self._events.add(user_id, track_id)


class GetHistory:
    """Онлайн-история пользователя."""

    def __init__(self, events: EventRepository) -> None:
        self._events = events

    def execute(self, user_id: int, limit: int) -> list[int]:
        """Последние прослушанные треки, самые свежие первыми."""
        return self._events.recent_tracks(user_id, limit)


class ClearHistory:
    """Очистка онлайн-истории пользователя."""

    def __init__(self, events: EventRepository) -> None:
        self._events = events

    def execute(self, user_id: int) -> int:
        """Удаляет историю и возвращает число удалённых событий."""
        return self._events.clear(user_id)
