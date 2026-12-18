"""Офлайн-данные из parquet: рекомендации, похожие треки, справочник.

Таблицы на десятки миллионов строк хранятся не в pandas и не в словарях,
а в виде «ключ → смещение → значения» (как CSR-матрица): отсортированный
массив ключей, массив смещений и плоский массив значений. Поиск по ключу
занимает O(log n), память на 67 млн рекомендаций около 270 МБ.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from service.domain import TrackInfo

logger = logging.getLogger(__name__)

# Загрузчик таблиц: (ключ файла, колонки) -> DataFrame.
# В сервисе это src.storage.load_parquet (локальная копия или S3).
TableLoader = Callable[[str, list[str]], pd.DataFrame]


@dataclass(frozen=True)
class GroupedArrays:
    """Значения, сгруппированные по отсортированному ключу.

    Attributes:
        keys: Уникальные ключи по возрастанию.
        offsets: Начало группы каждого ключа в `values`; длина
            len(keys) + 1.
        values: Значения всех групп подряд.
        scores: Необязательные оценки, выровненные с `values`.
    """

    keys: np.ndarray
    offsets: np.ndarray
    values: np.ndarray
    scores: np.ndarray | None = None

    @classmethod
    def from_sorted(
        cls,
        keys: np.ndarray,
        values: np.ndarray,
        scores: np.ndarray | None = None,
    ) -> GroupedArrays:
        """Строит группы из колонок, уже отсортированных по ключу.

        Raises:
            ValueError: Если ключи не отсортированы.
        """
        if len(keys) and np.any(keys[1:] < keys[:-1]):
            raise ValueError("keys must be sorted in ascending order")
        starts = np.flatnonzero(np.r_[True, keys[1:] != keys[:-1]])
        return cls(
            keys=keys[starts],
            offsets=np.r_[starts, len(keys)].astype(np.int64),
            values=values,
            scores=scores,
        )

    def _span(self, key: int) -> slice | None:
        pos = int(np.searchsorted(self.keys, key))
        if pos == len(self.keys) or self.keys[pos] != key:
            return None
        return slice(self.offsets[pos], self.offsets[pos + 1])

    def get(self, key: int) -> np.ndarray:
        """Значения группы или пустой массив, если ключа нет."""
        span = self._span(key)
        return self.values[:0] if span is None else self.values[span]

    def get_scored(self, key: int) -> list[tuple[int, float]]:
        """Пары (значение, оценка) группы."""
        span = self._span(key)
        if span is None or self.scores is None:
            return []
        return list(
            zip(
                self.values[span].tolist(),
                self.scores[span].tolist(),
            )
        )

    def __len__(self) -> int:
        return len(self.keys)


class ParquetOfflineRecommendations:
    """Персональные рекомендации и топ популярных."""

    def __init__(self, personal: GroupedArrays, popular: list[int]) -> None:
        self._personal = personal
        self._popular = popular

    @classmethod
    def load(
        cls, loader: TableLoader, key_recs: str, key_popular: str,
    ) -> ParquetOfflineRecommendations:
        """Читает recommendations.parquet и top_popular.parquet."""
        recs = loader(key_recs, ["user_id", "track_id", "rank"])
        users = recs["user_id"].to_numpy()
        ranks = recs["rank"].to_numpy()
        same_user = users[1:] == users[:-1]
        if np.any(same_user & (ranks[1:] <= ranks[:-1])):
            raise ValueError(f"{key_recs}: expected rows sorted by rank")
        personal = GroupedArrays.from_sorted(
            users, recs["track_id"].to_numpy(np.int64),
        )
        top = loader(key_popular, ["track_id", "rank"]).sort_values("rank")
        logger.info(
            "offline recs: %d users, %d rows; top popular: %d tracks",
            len(personal), len(personal.values), len(top),
        )
        return cls(personal, top["track_id"].astype(int).tolist())

    def personal(self, user_id: int) -> list[int]:
        """Персональные рекомендации ранкера (пустые, если их нет)."""
        return self._personal.get(user_id).tolist()

    def popular(self) -> list[int]:
        """Топ популярных."""
        return list(self._popular)

    @property
    def users_count(self) -> int:
        """Сколько пользователей имеют персональные рекомендации."""
        return len(self._personal)


class ParquetSimilarTracks:
    """Похожие треки (ALS i2i)."""

    def __init__(self, similar: GroupedArrays) -> None:
        self._similar = similar

    @classmethod
    def load(cls, loader: TableLoader, key: str) -> ParquetSimilarTracks:
        """Читает similar.parquet (отсортирован по track_id_1, rank)."""
        df = loader(key, ["track_id_1", "track_id_2", "score"])
        similar = GroupedArrays.from_sorted(
            df["track_id_1"].to_numpy(),
            df["track_id_2"].to_numpy(np.int64),
            df["score"].to_numpy(np.float32),
        )
        logger.info("similar: %d tracks", len(similar))
        return cls(similar)

    def similar(self, track_id: int, k: int) -> list[tuple[int, float]]:
        """До k похожих треков с оценкой близости."""
        return self._similar.get_scored(track_id)[:k]


class ParquetTrackCatalog:
    """Справочник треков: существование и названия."""

    def __init__(
        self, track_ids: np.ndarray, artists: np.ndarray, titles: np.ndarray,
    ) -> None:
        order = np.argsort(track_ids, kind="stable")
        self._ids = track_ids[order]
        self._artists = artists[order]
        self._titles = titles[order]

    @classmethod
    def load(cls, loader: TableLoader, key: str) -> ParquetTrackCatalog:
        """Читает items.parquet."""
        df = loader(key, ["track_id", "artist_name", "track_name"])
        logger.info("catalog: %d tracks", len(df))
        return cls(
            df["track_id"].to_numpy(np.int64),
            df["artist_name"].to_numpy(object),
            df["track_name"].to_numpy(object),
        )

    def _position(self, track_id: int) -> int | None:
        pos = int(np.searchsorted(self._ids, track_id))
        if pos < len(self._ids) and self._ids[pos] == track_id:
            return pos
        return None

    def exists(self, track_id: int) -> bool:
        """Есть ли трек в каталоге."""
        return self._position(track_id) is not None

    def describe(self, track_ids: Sequence[int]) -> dict[int, TrackInfo]:
        """Исполнитель и название для известных треков."""
        result = {}
        for track_id in track_ids:
            pos = self._position(track_id)
            if pos is not None:
                result[track_id] = TrackInfo(
                    artist=str(self._artists[pos]),
                    title=str(self._titles[pos]),
                )
        return result

    def __len__(self) -> int:
        return len(self._ids)
