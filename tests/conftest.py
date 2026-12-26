"""The tests use their own database, its_test. It is made from scratch on every run, so the dev database is never touched."""

import asyncio
import os
from collections.abc import AsyncIterator

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

DEV_URL = make_url(os.environ["DATABASE_URL"])
TEST_URL = DEV_URL.set(database="its_test")
os.environ["DATABASE_URL"] = TEST_URL.render_as_string(hide_password=False)  # before app reads its settings

from app.config import settings  # noqa: E402
from app.database import get_session  # noqa: E402
from app.main import app  # noqa: E402
from helpers import ADMIN_KEY  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def fresh_test_database():
    async def recreate() -> None:
        connection = await asyncpg.connect(DEV_URL.set(drivername="postgresql").render_as_string(hide_password=False))
        await connection.execute("DROP DATABASE IF EXISTS its_test WITH (FORCE)")
        await connection.execute("CREATE DATABASE its_test")
        await connection.close()

    asyncio.run(recreate())
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture
def run_in_database():
    """Runs an async function with a database session. Everything it writes is undone afterwards, also after a commit."""

    def run(check) -> None:
        async def main() -> None:
            engine = create_async_engine(settings.database_url)
            try:
                async with engine.connect() as connection:
                    transaction = await connection.begin()
                    async with new_session(connection) as session:
                        await check(session)
                    await transaction.rollback()
            finally:
                await engine.dispose()

        asyncio.run(main())

    return run


@pytest.fixture
def run_with_api(run_in_database, monkeypatch):
    """Like run_in_database, with a client that calls the API on the same database. The admin key is ADMIN_KEY."""
    monkeypatch.setattr(settings, "admin_key", SecretStr(ADMIN_KEY))

    def run(check) -> None:
        async def with_client(session: AsyncSession) -> None:
            connection = await session.connection()

            async def session_for_request() -> AsyncIterator[AsyncSession]:
                async with new_session(connection) as request_session:
                    yield request_session

            app.dependency_overrides[get_session] = session_for_request
            try:
                async with AsyncClient(transport=ASGITransport(app), base_url="http://localhost") as client:
                    await check(client, session)
            finally:
                app.dependency_overrides.clear()

        run_in_database(with_client)

    return run


def new_session(connection) -> AsyncSession:
    return AsyncSession(connection, expire_on_commit=False, join_transaction_mode="create_savepoint")
