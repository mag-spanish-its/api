from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy import DateTime, MetaData, Text, event, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.orm import Session as SyncSession

from app.config import settings

engine = create_async_engine(settings.database_url, hide_parameters=True)  # errors are logged without the values
new_session = async_sessionmaker(engine, expire_on_commit=False)

# Whose rows the database gives, besides a learner's id. See "Keeping learners apart" in the README
LOGIN = "login"  # learners and logins, to find out who is calling
EVERYONE = "everyone"  # only for the admin
SET_WHO = text("SELECT set_config('app.who', :who, true)")  # true = until the end of the transaction


async def act_as(session: AsyncSession, who: str) -> None:
    """Until this is called, a session gets no rows about learners at all."""
    session.info["who"] = who
    await session.execute(SET_WHO, {"who": who})


@event.listens_for(SyncSession, "after_begin")
def say_who(session: SyncSession, transaction, connection) -> None:
    connection.execute(SET_WHO, {"who": session.info.get("who", "")})


def owner_engine() -> AsyncEngine:
    """For migrations and loading the domain model, never for requests: the owner of the tables sees every learner."""
    if settings.owner_database_url is None:
        raise RuntimeError("OWNER_DATABASE_URL is not set")
    return create_async_engine(settings.owner_database_url, hide_parameters=True)


class Base(DeclarativeBase):
    """Every table class inherits from this."""

    # Fixed names for keys and indexes, so later migrations can refer to them.
    metadata = MetaData(
        naming_convention={
            "pk": "pk_%(table_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        }
    )
    type_annotation_map = {
        str: Text,
        datetime: DateTime(timezone=True),
        list[Any]: JSONB(none_as_null=True),
        dict[str, Any]: JSONB(none_as_null=True),
    }


async def get_session() -> AsyncIterator[AsyncSession]:
    async with new_session() as session:
        yield session


Session = Annotated[AsyncSession, Depends(get_session)]  # for endpoints
