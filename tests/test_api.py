"""HTTP-уровень: три сценария из задания и ошибки ввода."""

from alembic import command
from sqlalchemy import create_engine, inspect

from service.adapters.sql_events import alembic_config
from tests.conftest import PERSONAL, POPULAR


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["users_with_personal"] == 1


def test_user_without_personal_gets_popular(client):
    body = client.get("/recommendations/2").json()
    assert body["has_personal"] is False
    assert [i["track_id"] for i in body["items"]] == POPULAR[:4]
    assert {i["source"] for i in body["items"]} == {"offline_popular"}


def test_user_with_personal_without_history(client):
    body = client.get("/recommendations/1", params={"k": 3}).json()
    assert body["has_personal"] is True and body["online_history"] == []
    assert [i["track_id"] for i in body["items"]] == PERSONAL[1][:3]
    assert {i["source"] for i in body["items"]} == {"offline_personal"}
    assert body["items"][0]["artist"] == "artist 101"


def test_user_with_personal_and_history(client):
    for track_id in (301, 302):
        assert client.post(
            "/events", json={"user_id": 1, "track_id": track_id},
        ).status_code == 201
    body = client.get("/recommendations/1", params={"k": 6}).json()
    assert body["online_history"] == [302, 301]
    got = [(i["track_id"], i["source"]) for i in body["items"]]
    # Онлайн: похожие на 302 и 301 по убыванию близости (321, 311, 312, 101).
    # 101 первым забирает офлайн-позиция, онлайн-список его уже пропустит.
    assert got == [
        (321, "online"), (101, "offline_personal"),
        (311, "online"), (102, "offline_personal"),
        (312, "online"), (103, "offline_personal"),
    ]


def test_listened_tracks_are_excluded(client):
    client.post("/events", json={"user_id": 1, "track_id": 101})
    body = client.get("/recommendations/1", params={"k": 6}).json()
    assert 101 not in [i["track_id"] for i in body["items"]]


def test_other_release_of_listened_song_is_excluded(client):
    # 105 в каталоге это та же песня, что 301 (другой релиз).
    client.post("/events", json={"user_id": 1, "track_id": 301})
    body = client.get("/recommendations/1", params={"k": 20}).json()
    got = [i["track_id"] for i in body["items"]]
    assert 105 not in got and 301 not in got
    assert 104 in got and 106 in got


def test_history_and_clear(client):
    for track_id in (301, 302, 303):
        client.post("/events", json={"user_id": 7, "track_id": track_id})
    assert client.get("/events/7", params={"limit": 2}).json()[
        "track_ids"
    ] == [303, 302]
    assert client.delete("/events/7").json()["deleted"] == 3
    assert client.get("/events/7").json()["track_ids"] == []


def test_unknown_track_is_404(client):
    response = client.post("/events", json={"user_id": 1, "track_id": 999})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "unknown_track"


def test_validation_errors(client):
    assert client.get("/recommendations/-1").status_code == 422
    assert client.get("/recommendations/1", params={"k": 0}).status_code == 422
    assert client.post("/events", json={"user_id": 1}).status_code == 422


def test_k_is_capped(client):
    body = client.get("/recommendations/2", params={"k": 10_000}).json()
    assert len(body["items"]) == len(POPULAR)


def test_migration_round_trip(db_url):
    config = alembic_config(db_url)

    def tables() -> list[str]:
        return inspect(create_engine(db_url)).get_table_names()

    command.downgrade(config, "base")
    assert "online_events" not in tables()
    command.upgrade(config, "head")
    assert "online_events" in tables()
