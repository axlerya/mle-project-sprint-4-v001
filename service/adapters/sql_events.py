"""Онлайн-история прослушиваний в SQL-базе (SQLAlchemy 2.0).

Схему создаёт только Alembic (`migrations/`); здесь ORM-модель для
запросов и репозиторий, реализующий порт `EventRepository`.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import (
    BigInteger,
    DateTime,
    Index,
    Integer,
    MetaData,
    create_engine,
    delete,
    func,
    select,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"

# Явные имена ограничений и индексов: их можно портативно удалить
# в downgrade() и сравнить при `alembic check`.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Базовый класс ORM-моделей сервиса."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class OnlineEvent(Base):
    """Одно онлайн-прослушивание трека пользователем."""

    __tablename__ = "online_events"
    __table_args__ = (Index(None, "user_id", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    track_id: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
    )


def make_engine(url: str) -> Engine:
    """Создаёт engine; для файловой SQLite создаёт и каталог."""
    connect_args = {}
    if url.startswith("sqlite"):
        # FastAPI выполняет синхронные обработчики в пуле потоков.
        connect_args["check_same_thread"] = False
        db_path = url.split("///", 1)[-1]
        if db_path and db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True)


def alembic_config(url: str) -> Config:
    """Конфиг Alembic проекта с подставленным URL базы."""
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("sqlalchemy.url", url)
    # Не перенастраивать логирование приложения из alembic.ini.
    config.attributes["configure_logger"] = False
    return config


def upgrade_to_head(url: str) -> None:
    """Применяет все миграции (`alembic upgrade head`)."""
    command.upgrade(alembic_config(url), "head")


class SqlEventRepository:
    """Реализация `EventRepository` поверх SQLAlchemy.

    Каждая операция открывает свою короткую транзакцию, поэтому
    репозиторий безопасно использовать из нескольких потоков.
    """

    def __init__(self, session_factory: sessionmaker) -> None:
        self._sessions = session_factory

    @classmethod
    def from_url(cls, url: str) -> SqlEventRepository:
        """Репозиторий поверх базы по URL."""
        return cls(sessionmaker(make_engine(url), expire_on_commit=False))

    def add(self, user_id: int, track_id: int) -> None:
        """Сохраняет прослушивание."""
        with self._sessions.begin() as session:
            session.add(OnlineEvent(user_id=user_id, track_id=track_id))

    def recent_tracks(self, user_id: int, limit: int) -> list[int]:
        """Последние прослушанные треки, самые свежие первыми."""
        stmt = (
            select(OnlineEvent.track_id)
            .where(OnlineEvent.user_id == user_id)
            .order_by(OnlineEvent.id.desc())
            .limit(limit)
        )
        with self._sessions() as session:
            return list(session.execute(stmt).scalars())

    def clear(self, user_id: int) -> int:
        """Удаляет онлайн-историю пользователя."""
        stmt = delete(OnlineEvent).where(OnlineEvent.user_id == user_id)
        with self._sessions.begin() as session:
            return session.execute(stmt).rowcount
