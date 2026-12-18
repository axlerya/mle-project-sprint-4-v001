"""Метрики качества рекомендаций: precision@K, recall@K, coverage, novelty.

Пары (user_id, track_id) кодируются одним int64-ключом: user_id << 27 | track_id
(track_id < 2^27, user_id < 2^36). Это позволяет сравнивать сотни миллионов пар
через отсортированные массивы, без тяжёлых merge.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TRACK_BITS = 27


def pair_key(user_ids, track_ids) -> np.ndarray:
    u = np.asarray(user_ids, dtype=np.int64)
    t = np.asarray(track_ids, dtype=np.int64)
    assert t.size == 0 or t.max() < 2**TRACK_BITS
    return (u << TRACK_BITS) | t


def sorted_keys(df: pd.DataFrame) -> np.ndarray:
    """Отсортированный массив ключей пар из df[user_id, track_id] — для быстрых проверок вхождения."""
    return np.sort(pair_key(df["user_id"].to_numpy(), df["track_id"].to_numpy()))


def isin_sorted(keys: np.ndarray, sorted_ref: np.ndarray) -> np.ndarray:
    """keys ∈ sorted_ref (sorted_ref отсортирован по возрастанию)."""
    if sorted_ref.size == 0:
        return np.zeros(len(keys), dtype=bool)
    pos = np.searchsorted(sorted_ref, keys)
    pos[pos == sorted_ref.size] = 0
    return sorted_ref[pos] == keys


def evaluate(
    recs: pd.DataFrame,
    test: pd.DataFrame,
    users: np.ndarray,
    k: int,
    n_items: int,
    history_keys: np.ndarray | None = None,
    item_popularity: pd.Series | None = None,
) -> dict:
    """Метрики для выдачи recs[user_id, track_id, rank] против test[user_id, track_id].

    users           — по кому усредняем (пользователь без рекомендаций даёт 0 попаданий);
    history_keys    — отсортированные ключи пар «уже слушал» (для novelty);
    item_popularity — доля пользователей train, слушавших трек (для novelty_selfinfo).
    """
    users = np.asarray(users)
    rk = recs.loc[(recs["rank"] <= k) & recs["user_id"].isin(users), ["user_id", "track_id"]]
    tst = test.loc[test["user_id"].isin(users), ["user_id", "track_id"]]

    hit = isin_sorted(pair_key(rk["user_id"], rk["track_id"]), sorted_keys(tst))
    hits = pd.Series(hit, index=rk["user_id"].to_numpy()).groupby(level=0).sum()
    n_rel = tst.groupby("user_id").size()

    hits = hits.reindex(users, fill_value=0).to_numpy()
    n_rel = n_rel.reindex(users, fill_value=0).to_numpy()
    has_rel = n_rel > 0

    out = {
        "users": int(len(users)),
        f"precision@{k}": float(np.mean(hits / k)),
        f"recall@{k}": float(np.mean(hits[has_rel] / n_rel[has_rel])) if has_rel.any() else float("nan"),
        "coverage": rk["track_id"].nunique() / n_items,
    }
    if history_keys is not None:
        seen = isin_sorted(pair_key(rk["user_id"], rk["track_id"]), history_keys)
        out[f"novelty@{k}"] = float(pd.Series(~seen, index=rk["user_id"].to_numpy()).groupby(level=0).mean().mean())
    if item_popularity is not None:
        p = rk["track_id"].map(item_popularity).fillna(0).to_numpy()
        p = np.clip(p, 1e-9, 1)
        out[f"novelty_selfinfo@{k}"] = float(np.mean(-np.log2(p)))
    return out
