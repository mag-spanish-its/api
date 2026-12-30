"""The tests use their own database, its_test. It is made from scratch on every run, so the dev database is never touched."""

import asyncio
import os
from collections.abc import AsyncIterator

import asyncpg
import httpx2
import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from pydantic_ai.providers.openrouter import OpenRouterProvider
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

DEV_URL = make_url(os.environ["OWNER_DATABASE_URL"])
for name in ("DATABASE_URL", "OWNER_DATABASE_URL"):  # before app reads its settings
    os.environ[name] = make_url(os.environ[name]).set(database="its_test").render_as_string(hide_password=False)
os.environ.pop("OPENROUTER_API_KEY", None)  # so that no test can call a real model

from app.config import settings  # noqa: E402
from app.database import get_session  # noqa: E402
from app.llm import ask  # noqa: E402
from app.main import app  # noqa: E402
from helpers import ADMIN_KEY, FakeOpenRouter  # noqa: E402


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
            engine = create_async_engine(settings.owner_database_url)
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
    """Like run_in_database, with a client that calls the API on the same database. The admin key is ADMIN_KEY.

    Requests run as its_app, so the database guards them as in production. The checks of the test see everything."""
    monkeypatch.setattr(settings, "admin_key", SecretStr(ADMIN_KEY))

    def run(check) -> None:
        async def with_client(session: AsyncSession) -> None:
            connection = await session.connection()

            async def session_for_request() -> AsyncIterator[AsyncSession]:
                await connection.execute(text("SET ROLE its_app"))
                try:
                    async with new_session(connection) as request_session:
                        yield request_session
                finally:
                    await connection.execute(text("RESET ROLE"))

            app.dependency_overrides[get_session] = session_for_request
            try:
                async with AsyncClient(transport=ASGITransport(app), base_url="http://localhost") as client:
                    await check(client, session)
            finally:
                app.dependency_overrides.clear()

        run_in_database(with_client)

    return run


@pytest.fixture
def openrouter(monkeypatch) -> FakeOpenRouter:
    """Put what it should answer in replies."""
    fake = FakeOpenRouter()
    monkeypatch.setattr(settings, "openrouter_api_key", SecretStr("test-key"))
    monkeypatch.setattr(ask, "OpenRouterProvider", lambda api_key: OpenRouterProvider(
        api_key=api_key, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(fake.answer))))
    return fake


def new_session(connection) -> AsyncSession:
    return AsyncSession(connection, expire_on_commit=False, join_transaction_mode="create_savepoint")
