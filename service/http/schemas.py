"""Схемы запросов и ответов API (Pydantic).

У каждого поля есть описание и у каждой модели пример: из них строится
документация OpenAPI (страница /docs).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from service.domain import Source

# Реальные треки из каталога: примеры в документации совпадают с тем,
# что вернёт сервис.
_EXAMPLE_ITEMS = [
    {
        "track_id": 23932939,
        "source": "online",
        "artist": "Jamie xx",
        "title": "Obvs",
    },
    {
        "track_id": 46409994,
        "source": "offline_personal",
        "artist": "Phantogram",
        "title": "When I'm Small",
    },
]


class EventCreate(BaseModel):
    """Онлайн-прослушивание, которое нужно сохранить."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"user_id": 1063908,
                                         "track_id": 17562661}]},
    )

    user_id: int = Field(ge=0, description="Идентификатор пользователя")
    track_id: int = Field(
        ge=0, description="Идентификатор трека; должен быть в каталоге",
    )


class EventCreated(BaseModel):
    """Подтверждение: прослушивание сохранено."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"user_id": 1063908,
                                         "track_id": 17562661}]},
    )

    user_id: int = Field(description="Идентификатор пользователя")
    track_id: int = Field(description="Идентификатор сохранённого трека")


class HistoryResponse(BaseModel):
    """Онлайн-история пользователя."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{
            "user_id": 1063908,
            "track_ids": [17562661, 16161246, 15848340],
        }]},
    )

    user_id: int = Field(description="Идентификатор пользователя")
    track_ids: list[int] = Field(
        description="Прослушанные треки, самые свежие первыми",
    )


class ClearedResponse(BaseModel):
    """Результат очистки онлайн-истории."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"user_id": 1063908, "deleted": 3}]},
    )

    user_id: int = Field(description="Идентификатор пользователя")
    deleted: int = Field(
        ge=0, description="Сколько событий удалено (0, если истории не было)",
    )


class RecommendationItem(BaseModel):
    """Один трек в выдаче."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [_EXAMPLE_ITEMS[0]]},
    )

    track_id: int = Field(description="Идентификатор трека")
    source: Source = Field(
        description="Источник рекомендации: `online` (похож на недавно "
        "прослушанные), `offline_personal` (персональные рекомендации "
        "ранкера), `offline_popular` (топ популярных)",
    )
    artist: str | None = Field(
        default=None,
        description="Исполнитель; null, если трека нет в справочнике",
    )
    title: str | None = Field(
        default=None,
        description="Название трека; null, если трека нет в справочнике",
    )


class RecommendationsResponse(BaseModel):
    """Смешанная выдача для пользователя."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{
            "user_id": 1063908,
            "has_personal": True,
            "online_history": [17562661, 16161246, 15848340],
            "items": _EXAMPLE_ITEMS,
        }]},
    )

    user_id: int = Field(description="Идентификатор пользователя")
    has_personal: bool = Field(
        description="Есть ли персональные офлайн-рекомендации; если нет, "
        "офлайн-часть выдачи берётся из топа популярных",
    )
    online_history: list[int] = Field(
        description="Онлайн-история, учтённая в выдаче, свежие первыми",
    )
    items: list[RecommendationItem] = Field(
        description="Рекомендации по порядку показа: нечётные позиции "
        "онлайн, чётные офлайн (если оба источника не пусты)",
    )


class HealthResponse(BaseModel):
    """Состояние сервиса и объём загруженных данных."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{
            "status": "ok",
            "users_with_personal": 1342566,
            "catalog_tracks": 1000000,
        }]},
    )

    status: str = Field(description="`ok`, если сервис готов отвечать")
    users_with_personal: int = Field(
        description="Сколько пользователей имеют персональные рекомендации",
    )
    catalog_tracks: int = Field(description="Сколько треков в справочнике")


class ErrorDetail(BaseModel):
    """Описание ошибки."""

    code: str = Field(
        description="Машиночитаемый код: `unknown_track`, "
        "`validation_error`, `not_found`, `method_not_allowed`, "
        "`internal_error`",
    )
    message: str = Field(description="Понятное человеку сообщение")
    details: list[dict[str, Any]] | None = Field(
        default=None,
        description="Подробности: для `validation_error` список полей "
        "с ошибками (`loc` путь к полю, `msg` текст, `type` тип ошибки)",
    )


class ErrorResponse(BaseModel):
    """Единый формат всех ошибок сервиса."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{
            "error": {
                "code": "unknown_track",
                "message": "track 999999999 is not in the catalog",
                "details": None,
            },
        }]},
    )

    error: ErrorDetail = Field(description="Что пошло не так")
