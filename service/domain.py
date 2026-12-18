"""Правила смешивания онлайн- и офлайн-рекомендаций.

Внутренний слой: чистый Python без фреймворков, БД и форматов файлов.
Здесь живёт всё, что отвечает на вопрос «какие треки и в каком порядке
показать», и ничего о том, откуда эти треки взялись.
"""

from __future__ import annotations

import enum
from collections.abc import Callable, Hashable, Iterable, Iterator, Sequence
from dataclasses import dataclass

UNKNOWN_ARTIST = "unknown"


class Source(str, enum.Enum):
    """Откуда взялась рекомендация."""

    ONLINE = "online"
    OFFLINE_PERSONAL = "offline_personal"
    OFFLINE_POPULAR = "offline_popular"


@dataclass(frozen=True)
class Recommendation:
    """Один трек в итоговой выдаче."""

    track_id: int
    source: Source


@dataclass(frozen=True)
class TrackInfo:
    """Человекочитаемое описание трека."""

    artist: str
    title: str


def song_identity(
    tracks: dict[int, TrackInfo],
) -> Callable[[int], Hashable]:
    """Ключ «одна и та же песня» для треков с известным описанием.

    В каталоге одна песня часто лежит несколькими релизами (альбом,
    сингл, сборник) с разными track_id. Такие треки получают общий
    ключ (исполнитель, название) без учёта регистра. Трек без описания
    или с неизвестным исполнителем остаётся сам по себе.

    Args:
        tracks: Описания треков по track_id.

    Returns:
        Функция track_id -> ключ песни.
    """

    def identity(track_id: int) -> Hashable:
        info = tracks.get(track_id)
        if info is None or info.artist.casefold() == UNKNOWN_ARTIST:
            return track_id
        return (info.artist.casefold(), info.title.casefold())

    return identity


def unique_in_order(track_ids: Iterable[int]) -> list[int]:
    """Убирает повторы, сохраняя порядок первого появления.

    Args:
        track_ids: Идентификаторы треков, возможно с повторами.

    Returns:
        Список без повторов в исходном порядке.
    """
    return list(dict.fromkeys(track_ids))


def merge_online(
    similar_lists: Iterable[Sequence[tuple[int, float]]],
) -> list[int]:
    """Объединяет похожие треки для нескольких прослушанных треков.

    Трек, похожий сразу на несколько прослушанных, получает наибольшую
    из своих оценок близости. Итог сортируется по убыванию оценки; при
    равенстве сохраняется порядок появления (сначала похожие на самый
    свежий трек).

    Args:
        similar_lists: Для каждого прослушанного трека список пар
            (track_id, score) похожих треков.

    Returns:
        Идентификаторы треков по убыванию близости.
    """
    best: dict[int, float] = {}
    for similar in similar_lists:
        for track_id, score in similar:
            if score > best.get(track_id, float("-inf")):
                best[track_id] = score
    return sorted(best, key=lambda track_id: -best[track_id])


def _next_new(
    candidates: Iterator[int],
    seen: set[Hashable],
    identity: Callable[[int], Hashable],
) -> int | None:
    """Возвращает следующий ещё не показанный трек или None."""
    for track_id in candidates:
        if identity(track_id) not in seen:
            return track_id
    return None


def _same_track(track_id: int) -> Hashable:
    return track_id


def blend(
    online: Sequence[int],
    offline: Sequence[int],
    offline_source: Source,
    exclude: Iterable[int],
    k: int,
    identity: Callable[[int], Hashable] = _same_track,
) -> list[Recommendation]:
    """Смешивает онлайн- и офлайн-рекомендации чередованием.

    Нечётные позиции (1, 3, 5, ...) берутся из онлайн-списка, чётные
    (2, 4, ...) из офлайн-списка. Если один источник закончился, выдача
    добирается из другого. Треки из `exclude` (уже прослушанные) и
    повторы пропускаются; что считать повтором, задаёт `identity`.

    Args:
        online: Онлайн-кандидаты по убыванию релевантности.
        offline: Офлайн-кандидаты по убыванию релевантности.
        offline_source: Чем являются офлайн-кандидаты: персональными
            рекомендациями или топом популярных.
        exclude: Треки, которые нельзя рекомендовать.
        k: Сколько рекомендаций вернуть.
        identity: Ключ повтора; по умолчанию сам track_id, а
            `song_identity` склеивает разные релизы одной песни.

    Returns:
        Не более k рекомендаций с указанием источника.
    """
    if k <= 0:
        return []
    seen = {identity(track_id) for track_id in exclude}
    streams = [
        (iter(online), Source.ONLINE),
        (iter(offline), offline_source),
    ]
    active = [True, True]
    result: list[Recommendation] = []
    turn = 0
    while len(result) < k and any(active):
        index = turn % 2
        turn += 1
        if not active[index]:
            continue
        candidates, source = streams[index]
        track_id = _next_new(candidates, seen, identity)
        if track_id is None:
            active[index] = False
            continue
        seen.add(identity(track_id))
        result.append(Recommendation(track_id, source))
    return result
