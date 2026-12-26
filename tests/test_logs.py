import asyncio
import json
import logging
from io import StringIO

import pytest
import structlog
from fastapi import FastAPI
from helpers import ADMIN, ADMIN_KEY, create_learner, log_in
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.database import engine
from app.logs import RequestLog, make_handler


class Output(StringIO):
    def events(self) -> list[dict]:
        return [json.loads(line) for line in self.getvalue().splitlines()]

    def event(self, name: str) -> dict:
        return next(event for event in self.events() if event["event"] == name)


@pytest.fixture(params=["json", "console"])
def any_format(request):
    yield from capture(as_json=request.param == "json")


@pytest.fixture
def output():
    yield from capture(as_json=True)


def capture(as_json: bool):
    output = Output()
    handler = make_handler(output, as_json)
    logging.getLogger().addHandler(handler)
    yield output
    logging.getLogger().removeHandler(handler)


def test_every_request_is_logged_with_its_id(run_with_api, output):
    async def check(client, session) -> None:
        response = await client.get("/health?not=logged")
        line = output.event("request_finished")
        assert line["request"] == response.headers["X-Request-ID"]
        assert (line["method"], line["path"], line["status"]) == ("GET", "/health", 200)
        assert line["ms"] >= 0
        assert line["level"] == "info"

        other = await client.get("/me")
        assert other.headers["X-Request-ID"] != response.headers["X-Request-ID"]
        assert output.events()[-1]["status"] == 401

    run_with_api(check)


def test_lines_carry_the_learner_but_only_in_their_own_requests(run_with_api, output):
    async def check(client, session) -> None:
        learner = await create_learner(client)
        assert output.event("learner_created")["learner"] == learner["id"]
        await log_in(client, learner["access_code"])
        assert output.event("logged_in")["learner"] == learner["id"]

        await client.get("/me")
        assert output.events()[-1]["learner"] == learner["id"]
        await client.get("/health")
        assert "learner" not in output.events()[-1]

    run_with_api(check)


def test_refused_logins_and_admin_keys_are_warnings(run_with_api, output):
    async def check(client, session) -> None:
        await log_in(client, "AAAA-AAAA-AAAA-AAAA")
        await client.get("/admin/learners", headers={"X-Admin-Key": "wrong"})
        assert output.event("login_refused")["level"] == "warning"
        assert output.event("admin_refused")["level"] == "warning"

    run_with_api(check)


def test_secrets_and_emails_are_never_logged(run_with_api, any_format):
    async def check(client, session) -> None:
        learner = await create_learner(client, "P01", "ana@example.com")
        same_email = {"label": "P02", "email": "ana@example.com"}
        assert (await client.post("/admin/learners", headers=ADMIN, json=same_email)).status_code == 409
        await log_in(client, learner["access_code"])
        cookie = client.cookies["its_session"]
        await log_in(client, "WRNG-WRNG-WRNG-WRNG")
        await client.post(f"/admin/learners/{learner['id']}/code", headers=ADMIN)
        structlog.get_logger().info("careless", email="ana@example.com", access_code=learner["access_code"])

        logged = any_format.getvalue()
        assert "careless" in logged
        for secret in (learner["access_code"], cookie, "WRNG", ADMIN_KEY, "ana@example.com"):
            assert secret not in logged

    run_with_api(check)


def test_a_crash_is_logged_in_full_and_the_caller_gets_the_id(any_format):
    broken = FastAPI()
    broken.add_middleware(RequestLog)

    @broken.get("/broken")
    async def crash():
        secret = "-".join(["hidden", "value"])
        raise RuntimeError("it broke" if secret else "")

    async def check() -> None:
        async with AsyncClient(transport=ASGITransport(broken), base_url="http://localhost") as client:
            response = await client.get("/broken")
        request_id = response.headers["X-Request-ID"]
        assert response.status_code == 500
        assert response.json() == {"detail": "Something went wrong on our side", "request_id": request_id}

        logged = any_format.getvalue()
        assert "request_failed" in logged and "RuntimeError" in logged and "in crash" in logged
        assert logged.count(request_id) == 2  # request_failed and request_finished
        assert "hidden-value" not in logged  # no values of variables

    asyncio.run(check())


def test_database_errors_do_not_show_the_values():
    async def check() -> None:
        try:
            async with engine.connect() as connection:
                with pytest.raises(DBAPIError) as error:
                    query = text("select * from no_such_table where email = :email")
                    await connection.execute(query, {"email": "ana@example.com"})
            assert "ana@example.com" not in str(error.value)
        finally:
            await engine.dispose()

    asyncio.run(check())


def test_a_row_refused_by_the_database_is_not_logged(run_in_database, any_format):
    async def check(session) -> None:
        try:
            await session.execute(text("insert into app.learners (label, email) values ('P01', 'ana@example.com')"))
        except DBAPIError:
            structlog.get_logger().exception("request_failed")
        logged = any_format.getvalue()
        assert "NotNullViolation" in logged and "DETAIL:  [hidden]" in logged
        assert "Failing row" not in logged

    run_in_database(check)
