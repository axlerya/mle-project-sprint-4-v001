"""FastAPI-сервис рекомендаций треков.

Внешний слой и точка сборки (composition root): здесь создаются
адаптеры, из них собираются сценарии, а HTTP-обработчики только
переводят запросы в вызовы сценариев и ответы в JSON.

Запуск:
    uvicorn recommendations_service:app --host 127.0.0.1 --port 8000

Эндпоинты:
    GET    /health                      состояние и объём загруженных данных
    GET    /recommendations/{user_id}   смешанные рекомендации (?k=10)
    POST   /events                      записать онлайн-прослушивание
    GET    /events/{user_id}            онлайн-история (?limit=10)
    DELETE /events/{user_id}            очистить онлайн-историю
"""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, FastAPI, Path, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from service.adapters.offline_store import (
    ParquetOfflineRecommendations,
    ParquetSimilarTracks,
    ParquetTrackCatalog,
)
from service.adapters.sql_events import SqlEventRepository, upgrade_to_head
from service.domain import Recommendation, Source, TrackInfo
from service.settings import ServiceSettings
from service.use_cases import (
    AddEvent,
    ClearHistory,
    GetHistory,
    GetRecommendations,
    UnknownTrackError,
)

logger = logging.getLogger("recommendations_service")

UserId = Annotated[int, Path(ge=0, description="Идентификатор пользователя")]


# ---------------------------------------------------------------- схемы API


class EventCreate(BaseModel):
    """Запрос на запись онлайн-прослушивания."""

    user_id: int = Field(ge=0)
    track_id: int = Field(ge=0)


class EventCreated(BaseModel):
    """Подтверждение записи события."""

    user_id: int
    track_id: int


class HistoryResponse(BaseModel):
    """Онлайн-история пользователя, самые свежие треки первыми."""

    user_id: int
    track_ids: list[int]


class ClearedResponse(BaseModel):
    """Результат очистки истории."""

    user_id: int
    deleted: int


class RecommendationItem(BaseModel):
    """Один трек в выдаче."""

    track_id: int
    source: Source
    artist: str | None = None
    title: str | None = None


class RecommendationsResponse(BaseModel):
    """Смешанная выдача для пользователя."""

    user_id: int
    has_personal: bool = Field(
        description="Есть ли у пользователя персональные офлайн-рекомендации",
    )
    online_history: list[int] = Field(
        description="Онлайн-история, учтённая в выдаче (свежие первыми)",
    )
    items: list[RecommendationItem]


class HealthResponse(BaseModel):
    """Состояние сервиса."""

    status: str
    users_with_personal: int
    catalog_tracks: int


def _to_item(
    item: Recommendation, tracks: dict[int, TrackInfo],
) -> RecommendationItem:
    """Доменная рекомендация -> элемент ответа API."""
    info = tracks.get(item.track_id)
    return RecommendationItem(
        track_id=item.track_id,
        source=item.source,
        artist=info.artist if info else None,
        title=info.title if info else None,
    )


# ------------------------------------------------------- сборка зависимостей


@dataclass(frozen=True)
class Container:
    """Собранные сценарии и сведения для /health."""

    get_recommendations: GetRecommendations
    add_event: AddEvent
    get_history: GetHistory
    clear_history: ClearHistory
    users_with_personal: int
    catalog_tracks: int
    settings: ServiceSettings


def build_container(settings: ServiceSettings) -> Container:
    """Загружает офлайн-данные, готовит базу и собирает сценарии."""
    from src.storage import load_parquet  # S3 + локальная копия

    def loader(key: str, columns: list[str]):
        return load_parquet(key, columns=columns)

    started = time.perf_counter()
    offline = ParquetOfflineRecommendations.load(
        loader, settings.key_recommendations, settings.key_top_popular,
    )
    similar = ParquetSimilarTracks.load(loader, settings.key_similar)
    catalog = ParquetTrackCatalog.load(loader, settings.key_items)
    if settings.run_migrations:
        upgrade_to_head(settings.events_db_url)
    events = SqlEventRepository.from_url(settings.events_db_url)
    logger.info("data loaded in %.1f s", time.perf_counter() - started)
    return Container(
        get_recommendations=GetRecommendations(
            offline, similar, catalog, events, settings.blend,
        ),
        add_event=AddEvent(catalog, events),
        get_history=GetHistory(events),
        clear_history=ClearHistory(events),
        users_with_personal=offline.users_count,
        catalog_tracks=len(catalog),
        settings=settings,
    )


def get_container(request: Request) -> Container:
    """Зависимость FastAPI: собранные сценарии приложения."""
    return request.app.state.container


ContainerDep = Annotated[Container, Depends(get_container)]


# -------------------------------------------------------------- приложение


def create_app(
    container_factory: Callable[[], Container] | None = None,
) -> FastAPI:
    """Фабрика приложения.

    Args:
        container_factory: Как собрать сценарии. По умолчанию грузит
            данные из S3 по настройкам окружения; тесты передают свою
            сборку с фейковыми адаптерами.

    Returns:
        Готовое приложение FastAPI.
    """
    if container_factory is None:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )

        def container_factory() -> Container:
            return build_container(ServiceSettings.from_env())

    factory = container_factory

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.container = factory()
        yield

    app = FastAPI(
        title="Рекомендации треков",
        version="1.0.0",
        description="Смешивание онлайн- (похожие на свежие прослушивания) "
        "и офлайн-рекомендаций (ALS + ранкер или топ популярных).",
        lifespan=lifespan,
    )

    @app.exception_handler(UnknownTrackError)
    async def unknown_track_handler(
        request: Request, exc: UnknownTrackError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"error": {"code": "unknown_track", "message": str(exc)}},
        )

    @app.get("/health", response_model=HealthResponse, tags=["service"])
    def health(container: ContainerDep) -> HealthResponse:
        return HealthResponse(
            status="ok",
            users_with_personal=container.users_with_personal,
            catalog_tracks=container.catalog_tracks,
        )

    @app.get(
        "/recommendations/{user_id}",
        response_model=RecommendationsResponse,
        tags=["recommendations"],
    )
    def recommendations(
        user_id: UserId,
        container: ContainerDep,
        k: Annotated[int | None, Query(ge=1)] = None,
    ) -> RecommendationsResponse:
        settings = container.settings
        size = min(k or settings.default_k, settings.max_k)
        result = container.get_recommendations.execute(user_id, size)
        return RecommendationsResponse(
            user_id=result.user_id,
            has_personal=result.has_personal,
            online_history=result.online_history,
            items=[_to_item(item, result.tracks) for item in result.items],
        )

    @app.post(
        "/events",
        response_model=EventCreated,
        status_code=status.HTTP_201_CREATED,
        tags=["events"],
    )
    def add_event(event: EventCreate, container: ContainerDep) -> EventCreated:
        container.add_event.execute(event.user_id, event.track_id)
        return EventCreated(user_id=event.user_id, track_id=event.track_id)

    @app.get(
        "/events/{user_id}", response_model=HistoryResponse, tags=["events"],
    )
    def history(
        user_id: UserId,
        container: ContainerDep,
        limit: Annotated[int, Query(ge=1, le=1000)] = 10,
    ) -> HistoryResponse:
        tracks = container.get_history.execute(user_id, limit)
        return HistoryResponse(user_id=user_id, track_ids=tracks)

    @app.delete(
        "/events/{user_id}", response_model=ClearedResponse, tags=["events"],
    )
    def clear_history(
        user_id: UserId, container: ContainerDep,
    ) -> ClearedResponse:
        deleted = container.clear_history.execute(user_id)
        return ClearedResponse(user_id=user_id, deleted=deleted)

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run("recommendations_service:app", host="127.0.0.1", port=8000)
