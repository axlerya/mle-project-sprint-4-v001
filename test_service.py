"""Тестирование запущенного сервиса рекомендаций.

Сначала запустите сервис:
    uvicorn recommendations_service:app --host 127.0.0.1 --port 8000

Затем:
    python test_service.py            # вывод в консоль и в test_service.log

Пользователи взяты из реальных данных:
    47       появился только в тестовом периоде: персональных рекомендаций нет;
    122675   есть персональные рекомендации, онлайн-историю не задаём;
    1063908  есть персональные рекомендации, онлайн-история: его реальные
             первые прослушивания 16.12.2022 (M83, Crystal Castles, Jamie xx).
"""

from __future__ import annotations

import logging
import os
import sys

import requests

BASE_URL = os.environ.get("SERVICE_URL", "http://127.0.0.1:8000")
LOG_FILE = "test_service.log"
K = 10

USER_WITHOUT_PERSONAL = 47
USER_PERSONAL_NO_HISTORY = 122675
USER_PERSONAL_WITH_HISTORY = 1063908
ONLINE_EVENTS = [15848340, 16161246, 17562661]  # в порядке прослушивания
ONLINE_SONGS = {  # те же треки по названию: другие релизы тоже не советуем
    ("m83", "midnight city"),
    ("crystal castles", "courtship dating"),
    ("jamie xx", "girl"),
}
UNKNOWN_TRACK = 999_999_999

logger = logging.getLogger("test_service")
failures: list[str] = []


def setup_logging() -> None:
    """Логи одновременно в консоль и в файл (файл перезаписывается)."""
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    logger.setLevel(logging.INFO)
    for handler in (
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_FILE, mode="w", encoding="utf-8"),
    ):
        handler.setFormatter(formatter)
        logger.addHandler(handler)


def check(condition: bool, description: str) -> None:
    """Записывает результат проверки; провалы копятся в `failures`."""
    if condition:
        logger.info("  ok    %s", description)
    else:
        logger.error("  FAIL  %s", description)
        failures.append(description)


def get_recommendations(user_id: int, k: int = K) -> dict:
    response = requests.get(
        f"{BASE_URL}/recommendations/{user_id}", params={"k": k}, timeout=30,
    )
    response.raise_for_status()
    return response.json()


def add_event(user_id: int, track_id: int) -> requests.Response:
    return requests.post(
        f"{BASE_URL}/events",
        json={"user_id": user_id, "track_id": track_id},
        timeout=30,
    )


def clear_history(user_id: int) -> None:
    requests.delete(f"{BASE_URL}/events/{user_id}", timeout=30)


def log_recommendations(body: dict) -> None:
    """Печатает выдачу таблицей: позиция, источник, трек."""
    logger.info(
        "  user_id=%s has_personal=%s online_history=%s",
        body["user_id"], body["has_personal"], body["online_history"],
    )
    for pos, item in enumerate(body["items"], start=1):
        logger.info(
            "  %2d. %-17s %10d  %s — %s",
            pos, item["source"], item["track_id"],
            item["artist"], item["title"],
        )


def sources(body: dict) -> list[str]:
    return [item["source"] for item in body["items"]]


def track_ids(body: dict) -> list[int]:
    return [item["track_id"] for item in body["items"]]


def songs(body: dict) -> set[tuple[str, str]]:
    return {
        (item["artist"].casefold(), item["title"].casefold())
        for item in body["items"]
    }


def test_health() -> None:
    logger.info("=== Сервис доступен")
    body = requests.get(f"{BASE_URL}/health", timeout=30).json()
    logger.info("  %s", body)
    check(body["status"] == "ok", "статус ok")
    check(
        body["users_with_personal"] > 0,
        "персональные рекомендации загружены",
    )


def test_without_personal() -> None:
    logger.info(
        "=== 1. Пользователь без персональных рекомендаций (user_id=%d)",
        USER_WITHOUT_PERSONAL,
    )
    clear_history(USER_WITHOUT_PERSONAL)
    body = get_recommendations(USER_WITHOUT_PERSONAL)
    log_recommendations(body)
    check(body["has_personal"] is False, "персональных рекомендаций нет")
    check(len(body["items"]) == K, f"выдача из {K} треков")
    check(
        set(sources(body)) == {"offline_popular"},
        "вся выдача из топа популярных",
    )


def test_personal_without_history() -> None:
    logger.info(
        "=== 2. Есть персональные рекомендации, нет онлайн-истории "
        "(user_id=%d)",
        USER_PERSONAL_NO_HISTORY,
    )
    clear_history(USER_PERSONAL_NO_HISTORY)
    body = get_recommendations(USER_PERSONAL_NO_HISTORY)
    log_recommendations(body)
    check(body["has_personal"] is True, "персональные рекомендации есть")
    check(body["online_history"] == [], "онлайн-история пуста")
    check(len(body["items"]) == K, f"выдача из {K} треков")
    check(
        set(sources(body)) == {"offline_personal"},
        "вся выдача из персональных офлайн-рекомендаций",
    )


def test_personal_with_history() -> None:
    user_id = USER_PERSONAL_WITH_HISTORY
    logger.info(
        "=== 3. Есть персональные рекомендации и онлайн-история "
        "(user_id=%d)",
        user_id,
    )
    clear_history(user_id)
    offline_only = get_recommendations(user_id)
    logger.info("  до онлайн-событий (только офлайн):")
    log_recommendations(offline_only)

    for track_id in ONLINE_EVENTS:
        response = add_event(user_id, track_id)
        check(response.status_code == 201, f"событие {track_id} записано")
    history = requests.get(
        f"{BASE_URL}/events/{user_id}", params={"limit": 10}, timeout=30,
    ).json()["track_ids"]
    check(
        history == ONLINE_EVENTS[::-1],
        "история возвращается от свежих к старым",
    )

    body = get_recommendations(user_id)
    logger.info("  после онлайн-событий (смешанная выдача):")
    log_recommendations(body)
    got = track_ids(body)
    check(body["has_personal"] is True, "персональные рекомендации есть")
    check(
        body["online_history"] == ONLINE_EVENTS[::-1],
        "учтены все онлайн-события",
    )
    check(len(got) == K, f"выдача из {K} треков")
    check(len(set(got)) == len(got), "нет повторов")
    check(
        not set(got) & set(ONLINE_EVENTS),
        "прослушанные онлайн треки не рекомендуются",
    )
    check(
        not songs(body) & ONLINE_SONGS,
        "другие релизы прослушанных песен тоже не рекомендуются",
    )
    check(
        sources(body)[0::2] == ["online"] * (K // 2)
        and sources(body)[1::2] == ["offline_personal"] * (K // 2),
        "чередование: нечётные позиции онлайн, чётные офлайн",
    )
    offline_part = [
        i["track_id"] for i in body["items"] if i["source"] != "online"
    ]
    # Офлайн-позиции = персональные рекомендации по порядку, кроме треков,
    # уже занятых онлайн-позициями или прослушанных онлайн (в любом релизе).
    skipped = (set(got) - set(offline_part)) | set(ONLINE_EVENTS)
    expected = [
        item["track_id"]
        for item in offline_only["items"]
        if item["track_id"] not in skipped
        and (item["artist"].casefold(), item["title"].casefold())
        not in ONLINE_SONGS
    ]
    check(
        offline_part == expected[: len(offline_part)],
        "офлайн-часть сохраняет порядок персональных рекомендаций",
    )
    check(got != track_ids(offline_only), "онлайн-история изменила выдачу")


def test_without_personal_with_history() -> None:
    user_id = USER_WITHOUT_PERSONAL
    logger.info(
        "=== 4. Дополнительно: нет персональных, но есть онлайн-история "
        "(user_id=%d)",
        user_id,
    )
    clear_history(user_id)
    add_event(user_id, ONLINE_EVENTS[0])
    body = get_recommendations(user_id)
    log_recommendations(body)
    check(
        set(sources(body)) == {"online", "offline_popular"},
        "смешаны онлайн-рекомендации и топ популярных",
    )
    check(
        ("m83", "midnight city") not in songs(body),
        "другой релиз прослушанной песни не рекомендуется",
    )
    clear_history(user_id)


def test_errors() -> None:
    logger.info("=== 5. Дополнительно: ошибки ввода")
    response = add_event(USER_PERSONAL_NO_HISTORY, UNKNOWN_TRACK)
    check(response.status_code == 404, "неизвестный трек: 404")
    response = requests.get(
        f"{BASE_URL}/recommendations/{USER_PERSONAL_NO_HISTORY}",
        params={"k": 0},
        timeout=30,
    )
    check(response.status_code == 422, "k=0: 422")


def main() -> int:
    setup_logging()
    logger.info("Тестирование сервиса %s", BASE_URL)
    test_health()
    test_without_personal()
    test_personal_without_history()
    test_personal_with_history()
    test_without_personal_with_history()
    test_errors()
    clear_history(USER_PERSONAL_WITH_HISTORY)
    if failures:
        logger.error("Итог: провалено проверок: %d", len(failures))
        return 1
    logger.info("Итог: все проверки пройдены")
    return 0


if __name__ == "__main__":
    sys.exit(main())
