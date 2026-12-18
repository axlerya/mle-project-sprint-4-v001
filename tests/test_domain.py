"""Правила смешивания: проверяются без БД, HTTP и данных."""

from service.domain import (
    Source,
    TrackInfo,
    blend,
    merge_online,
    song_identity,
    unique_in_order,
)

ON, PERS, POP = Source.ONLINE, Source.OFFLINE_PERSONAL, Source.OFFLINE_POPULAR


def pairs(items):
    return [(r.track_id, r.source) for r in items]


def test_interleaves_online_first():
    items = blend([1, 2, 3], [10, 20, 30], PERS, exclude=[], k=5)
    assert pairs(items) == [(1, ON), (10, PERS), (2, ON), (20, PERS), (3, ON)]


def test_without_online_returns_offline_only():
    items = blend([], [10, 20, 30], POP, exclude=[], k=2)
    assert pairs(items) == [(10, POP), (20, POP)]


def test_fills_from_other_source_when_one_runs_out():
    items = blend([1], [10, 20, 30], PERS, exclude=[], k=4)
    assert pairs(items) == [(1, ON), (10, PERS), (20, PERS), (30, PERS)]


def test_skips_excluded_and_duplicates():
    # 10 есть в обоих источниках, 2 уже прослушан.
    items = blend([10, 2, 3], [10, 20], PERS, exclude=[2], k=4)
    assert pairs(items) == [(10, ON), (20, PERS), (3, ON)]


def test_non_positive_k():
    assert blend([1], [2], PERS, exclude=[], k=0) == []


def test_song_identity_merges_releases_of_one_song():
    tracks = {
        1: TrackInfo("M83", "Midnight City"),
        2: TrackInfo("m83", "MIDNIGHT CITY"),  # другой релиз
        3: TrackInfo("unknown", "Intro"),
        4: TrackInfo("unknown", "Intro"),  # неизвестный исполнитель
    }
    identity = song_identity(tracks)
    assert identity(1) == identity(2)
    assert identity(3) != identity(4)
    assert identity(99) == 99  # без описания: сам track_id


def test_blend_skips_other_release_of_listened_song():
    identity = song_identity({
        1: TrackInfo("M83", "Midnight City"),
        2: TrackInfo("M83", "Midnight City"),
    })
    items = blend([5], [2, 10], PERS, exclude=[1], k=3, identity=identity)
    assert pairs(items) == [(5, ON), (10, PERS)]


def test_merge_online_keeps_max_score_and_sorts():
    merged = merge_online([[(1, 0.5), (2, 0.9)], [(1, 0.95), (3, 0.1)]])
    assert merged == [1, 2, 3]


def test_unique_in_order():
    assert unique_in_order([3, 1, 3, 2, 1]) == [3, 1, 2]
