"""Общие фикстуры: фейковые офлайн-данные и настоящая SQLite с миграциями."""

from __future__ import annotations

from collections.abc import Iterator, Sequence

import pytest
from fastapi.testclient import TestClient

from recommendations_service import Container, create_app
from service.adapters.sql_events import SqlEventRepository, upgrade_to_head
from service.domain import TrackInfo
from service.settings import ServiceSettings
from service.use_cases import (
    AddEvent,
    BlendSettings,
    ClearHistory,
    GetHistory,
    GetRecommendations,
)

# Маленький мир: пользователь 1 с персональными рекомендациями, 2 без.
PERSONAL = {1: [101, 102, 103, 104, 105, 106]}
POPULAR = [201, 202, 203, 204, 205, 206]
SIMILAR = {
    301: [(311, 0.9), (312, 0.8), (101, 0.7)],
    302: [(321, 0.95), (311, 0.5)],
    303: [(331, 0.6)],
}
CATALOG = (
    {t for recs in PERSONAL.values() for t in recs}
    | set(POPULAR)
    | set(SIMILAR)
    | {t for pairs in SIMILAR.values() for t, _ in pairs}
)


class FakeOffline:
    def personal(self, user_id: int) -> list[int]:
        return list(PERSONAL.get(user_id, []))

    def popular(self) -> list[int]:
        return list(POPULAR)


class FakeSimilar:
    def similar(self, track_id: int, k: int) -> list[tuple[int, float]]:
        return SIMILAR.get(track_id, [])[:k]


# Трек 105 это другой релиз той же песни, что и 301.
SAME_SONG = {105: 301}


class FakeCatalog:
    def exists(self, track_id: int) -> bool:
        return track_id in CATALOG

    def describe(self, track_ids: Sequence[int]) -> dict[int, TrackInfo]:
        result = {}
        for t in track_ids:
            if t in CATALOG:
                song = SAME_SONG.get(t, t)
                result[t] = TrackInfo(
                    artist=f"artist {song}", title=f"track {song}",
                )
        return result


@pytest.fixture
def db_url(tmp_path) -> str:
    """Пустая SQLite-база, схема создаётся миграциями Alembic."""
    url = f"sqlite:///{(tmp_path / 'events.db').as_posix()}"
    upgrade_to_head(url)
    return url


@pytest.fixture
def events(db_url: str) -> SqlEventRepository:
    return SqlEventRepository.from_url(db_url)


@pytest.fixture
def client(events: SqlEventRepository) -> Iterator[TestClient]:
    settings = ServiceSettings(
        run_migrations=False,
        default_k=4,
        blend=BlendSettings(online_tracks=2, similar_per_track=10),
    )
    offline, similar, catalog = FakeOffline(), FakeSimilar(), FakeCatalog()

    def factory() -> Container:
        return Container(
            get_recommendations=GetRecommendations(
                offline, similar, catalog, events, settings.blend,
            ),
            add_event=AddEvent(catalog, events),
            get_history=GetHistory(events),
            clear_history=ClearHistory(events),
            users_with_personal=len(PERSONAL),
            catalog_tracks=len(CATALOG),
            settings=settings,
        )

    with TestClient(create_app(factory)) as test_client:
        yield test_client
