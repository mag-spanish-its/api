"""Run by every alembic command: connects to the database and tells Alembic which tables we want."""

import asyncio

from alembic import context

import app.domain.tables  # noqa: F401  registers the tables on Base
import app.learner.tables  # noqa: F401
from app.database import Base, engine
from app.logs import set_up_logging


def only_our_schemas(name, type_, parent_names) -> bool:
    return type_ != "schema" or name in ("domain", "app")


def migrate(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        include_schemas=True,
        include_name=only_our_schemas,
    )
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    async with engine.connect() as connection:
        await connection.run_sync(migrate)
    await engine.dispose()


set_up_logging()
asyncio.run(main())
