"""FastAPI-сервис рекомендаций треков.

Внешний слой и точка сборки (composition root): здесь создаются
адаптеры, из них собираются сценарии, а HTTP-обработчики только
переводят запросы в вызовы сценариев и ответы в JSON. Схемы API лежат
в `service/http/schemas.py`, обработка ошибок в `service/http/errors.py`.

Запуск:
    uvicorn recommendations_service:app --host 127.0.0.1 --port 8000

Эндпоинты:
    GET    /docs                        документация API (Scalar)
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
from fastapi.routing import APIRoute
from scalar_fastapi import AgentScalarConfig, add_scalar_reference

from service.adapters.offline_store import (
    ParquetOfflineRecommendations,
    ParquetSimilarTracks,
    ParquetTrackCatalog,
)
from service.adapters.sql_events import SqlEventRepository, upgrade_to_head
from service.domain import Recommendation, TrackInfo
from service.http import errors
from service.http.schemas import (
    ClearedResponse,
    EventCreate,
    EventCreated,
    HealthResponse,
    HistoryResponse,
    RecommendationItem,
    RecommendationsResponse,
)
from service.settings import ServiceSettings
from service.use_cases import (
    AddEvent,
    ClearHistory,
    GetHistory,
    GetRecommendations,
)

logger = logging.getLogger("recommendations_service")

API_DESCRIPTION = """
Сервис выдаёт рекомендации треков, смешивая онлайн- и офлайн-источники.

**Офлайн-рекомендации** рассчитаны заранее: персональные (кандидаты ALS,
переранжированные CatBoost) или, если их нет, топ популярных.

**Онлайн-рекомендации** строятся по свежей истории: клиент отправляет
прослушивания в `POST /events`, сервис берёт треки, похожие на последние
прослушанные.

**Смешивание:** нечётные позиции выдачи онлайн, чётные офлайн; если один
источник пуст, выдача добирается из другого. Прослушанные онлайн треки и
другие релизы тех же песен в выдачу не попадают.

**Ошибки** всегда в одном формате:
`{"error": {"code": "...", "message": "...", "details": ...}}`.
"""

TAGS = [
    {
        "name": "recommendations",
        "description": "Смешанные онлайн- и офлайн-рекомендации",
    },
    {
        "name": "events",
        "description": "Онлайн-история прослушиваний пользователя",
    },
    {"name": "service", "description": "Состояние сервиса"},
]

UserId = Annotated[
    int, Path(ge=0, description="Идентификатор пользователя"),
]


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


def _operation_id(route: APIRoute) -> str:
    """operationId = имя функции роута (удобно для генераторов SDK)."""
    return route.name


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
        description=API_DESCRIPTION,
        openapi_tags=TAGS,
        generate_unique_id_function=_operation_id,
        lifespan=lifespan,
        # Документация API в Scalar вместо встроенных Swagger UI и ReDoc.
        docs_url=None,
        redoc_url=None,
    )
    add_scalar_reference(
        app,
        route="/docs",
        # Без телеметрии, ИИ-агента и панели Developer Tools (Share,
        # Generate SDK): ничего не уходит наружу, кроме загрузки самого
        # скрипта Scalar с CDN.
        telemetry=False,
        agent=AgentScalarConfig(disabled=True),
        show_developer_tools="never",
    )
    errors.register_exception_handlers(app)
    _register_routes(app)
    return app


def _register_routes(app: FastAPI) -> None:
    """Объявляет эндпоинты."""

    @app.get(
        "/recommendations/{user_id}",
        response_model=RecommendationsResponse,
        tags=["recommendations"],
        summary="Получить рекомендации",
        response_description="Смешанная выдача с источником каждого трека",
        responses=errors.COMMON,
    )
    def get_recommendations(
        user_id: UserId,
        container: ContainerDep,
        k: Annotated[
            int | None,
            Query(
                ge=1,
                description="Сколько рекомендаций вернуть. По умолчанию "
                "10 (`DEFAULT_K`); значения больше 100 (`MAX_K`) "
                "уменьшаются до 100.",
            ),
        ] = None,
    ) -> RecommendationsResponse:
        """Смешивает онлайн- и офлайн-рекомендации для пользователя.

        - Есть онлайн-история: нечётные позиции заняты треками, похожими
          на 3 последних прослушанных, чётные офлайн-рекомендациями.
        - Нет онлайн-истории: выдача целиком офлайн.
        - Нет персональных рекомендаций (новый пользователь): офлайн-часть
          берётся из топа популярных. Неизвестный `user_id` это не ошибка,
          а новый пользователь.

        Прослушанные онлайн треки и другие релизы тех же песен исключаются.
        """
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
        summary="Записать прослушивание",
        response_description="Прослушивание сохранено",
        responses={**errors.UNKNOWN_TRACK, **errors.COMMON},
    )
    def add_event(
        event: EventCreate, container: ContainerDep,
    ) -> EventCreated:
        """Сохраняет онлайн-прослушивание трека пользователем.

        Последние прослушивания сразу учитываются в
        `GET /recommendations/{user_id}`. Повторное прослушивание того же
        трека сохраняется как новое событие.
        """
        container.add_event.execute(event.user_id, event.track_id)
        return EventCreated(user_id=event.user_id, track_id=event.track_id)

    @app.get(
        "/events/{user_id}",
        response_model=HistoryResponse,
        tags=["events"],
        summary="Получить онлайн-историю",
        response_description="Последние прослушивания, свежие первыми",
        responses=errors.COMMON,
    )
    def get_history(
        user_id: UserId,
        container: ContainerDep,
        limit: Annotated[
            int,
            Query(ge=1, le=1000, description="Сколько последних событий "
                  "вернуть, от 1 до 1000"),
        ] = 10,
    ) -> HistoryResponse:
        """Возвращает онлайн-историю пользователя, свежие треки первыми.

        Пустой список, если пользователь ещё ничего не слушал.
        """
        tracks = container.get_history.execute(user_id, limit)
        return HistoryResponse(user_id=user_id, track_ids=tracks)

    @app.delete(
        "/events/{user_id}",
        response_model=ClearedResponse,
        tags=["events"],
        summary="Очистить онлайн-историю",
        response_description="Сколько событий удалено",
        responses=errors.COMMON,
    )
    def clear_history(
        user_id: UserId, container: ContainerDep,
    ) -> ClearedResponse:
        """Удаляет всю онлайн-историю пользователя.

        Операция идемпотентна: для пользователя без истории возвращает
        `deleted: 0`. Офлайн-рекомендации не затрагиваются.
        """
        deleted = container.clear_history.execute(user_id)
        return ClearedResponse(user_id=user_id, deleted=deleted)

    @app.get(
        "/health",
        response_model=HealthResponse,
        tags=["service"],
        summary="Проверить состояние",
        response_description="Сервис готов, данные загружены",
        responses=errors.INTERNAL,
    )
    def health(container: ContainerDep) -> HealthResponse:
        """Проверка готовности и объём загруженных офлайн-данных."""
        return HealthResponse(
            status="ok",
            users_with_personal=container.users_with_personal,
            catalog_tracks=container.catalog_tracks,
        )


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("recommendations_service:app", host="127.0.0.1", port=8000)
