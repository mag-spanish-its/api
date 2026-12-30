import re
from datetime import UTC, datetime, timedelta

from helpers import ADMIN, ADMIN_KEY, create_learner, log_in
from sqlalchemy import func, select, text, update

from app.config import settings
from app.learner.tables import LoginSession
from app.main import app

PUBLIC = {("get", "/health"), ("post", "/login")}


def test_every_endpoint_is_protected(run_with_api):
    """A new endpoint must be protected, or added to PUBLIC on purpose."""

    async def check(client, session) -> None:
        unprotected = set()
        for path, methods in app.openapi()["paths"].items():
            for method in methods:
                response = await client.request(method, re.sub(r"{\w+}", "1", path))
                if response.status_code != 401:
                    unprotected.add((method, path))
        assert unprotected == PUBLIC

    run_with_api(check)


def test_a_learner_logs_in_with_their_code(run_with_api):
    async def check(client, session) -> None:
        learner = await create_learner(client, "P01", "Ana@Example.com ")
        assert learner["email"] == "ana@example.com"
        assert await log_in(client, learner["access_code"]) == 200

        me = await client.get("/me")
        assert me.json() == {"id": learner["id"], "label": "P01"}

        listed = (await client.get("/admin/learners", headers=ADMIN)).json()
        row = next(row for row in listed if row["id"] == learner["id"])
        assert row["last_active_at"] is not None
        assert "access_code" not in row

    run_with_api(check)


def test_two_learners_are_kept_apart(run_with_api):
    async def check(client, session) -> None:
        first, second = await create_learner(client, "P01"), await create_learner(client, "P02")
        assert first["access_code"] != second["access_code"]
        await log_in(client, first["access_code"])
        assert (await client.get("/me")).json()["id"] == first["id"]
        await log_in(client, second["access_code"])
        assert (await client.get("/me")).json()["id"] == second["id"]

    run_with_api(check)


def test_a_code_may_be_typed_carelessly_but_not_wrong(run_with_api):
    async def check(client, session) -> None:
        code = (await create_learner(client))["access_code"]
        assert await log_in(client, f" {code.lower().replace('-', ' ')} ") == 200
        assert await log_in(client, "AAAA-AAAA-AAAA-AAAA") == 401
        assert await log_in(client, "") == 401

    run_with_api(check)


def test_the_database_holds_no_usable_code_or_cookie(run_with_api):
    async def check(client, session) -> None:
        code = (await create_learner(client))["access_code"]
        await log_in(client, code)
        stored = ""
        for table in ("learners", "login_sessions"):
            stored += str((await session.execute(text(f"select * from app.{table}"))).all())
        assert code not in stored
        assert code.replace("-", "") not in stored
        assert client.cookies["its_session"] not in stored

    run_with_api(check)


def test_a_new_code_replaces_the_old_one_and_logs_out(run_with_api):
    async def check(client, session) -> None:
        learner = await create_learner(client)
        await log_in(client, learner["access_code"])
        response = await client.post(f"/admin/learners/{learner['id']}/code", headers=ADMIN)
        assert (await client.get("/me")).status_code == 401
        assert await log_in(client, learner["access_code"]) == 401
        assert await log_in(client, response.json()["access_code"]) == 200
        assert (await client.get("/me")).json()["id"] == learner["id"]

    run_with_api(check)


def test_a_learner_can_be_switched_off_and_on(run_with_api):
    async def check(client, session) -> None:
        learner = await create_learner(client)
        url = f"/admin/learners/{learner['id']}"
        await log_in(client, learner["access_code"])

        assert (await client.patch(url, headers=ADMIN, json={"active": False})).json()["active"] is False
        assert (await client.get("/me")).status_code == 401
        assert await log_in(client, learner["access_code"]) == 401

        await client.patch(url, headers=ADMIN, json={"active": True})
        assert (await client.get("/me")).status_code == 401  # they have to log in again
        assert await log_in(client, learner["access_code"]) == 200

    run_with_api(check)


def test_logging_out_and_expiry_end_a_login(run_with_api):
    async def check(client, session) -> None:
        code = (await create_learner(client))["access_code"]
        await log_in(client, code)
        cookie = client.cookies["its_session"]
        assert (await client.post("/logout")).status_code == 204
        client.cookies.set("its_session", cookie)  # a kept copy of the cookie is useless too
        assert (await client.get("/me")).status_code == 401

        client.cookies.clear()
        await log_in(client, code)
        await session.execute(update(LoginSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        await session.commit()
        assert (await client.get("/me")).status_code == 401

    run_with_api(check)


def test_a_new_login_replaces_the_one_of_the_same_browser(run_with_api):
    async def check(client, session) -> None:
        first, second = await create_learner(client, "P01"), await create_learner(client, "P02")
        await log_in(client, first["access_code"])
        phone = client.cookies["its_session"]
        client.cookies.clear()  # from here on another browser
        await log_in(client, first["access_code"])
        assert await count_logins(session) == 2

        await log_in(client, first["access_code"])
        await log_in(client, second["access_code"])  # also when somebody else logs in
        assert await count_logins(session) == 2
        assert await log_in(client, "AAAA-AAAA-AAAA-AAAA") == 401
        assert (await client.get("/me")).json()["id"] == second["id"]  # a wrong code does not log anybody out

        client.cookies.clear()
        client.cookies.set("its_session", phone)
        assert (await client.get("/me")).json()["id"] == first["id"]  # the phone stays logged in

    run_with_api(check)


async def count_logins(session) -> int:
    return await session.scalar(select(func.count()).select_from(LoginSession))


def in_days(learner: dict) -> int:
    return round((datetime.fromisoformat(learner["access_expires_at"]) - datetime.now(UTC)) / timedelta(days=1))


def test_access_ends_after_a_year_unless_the_date_is_moved(run_with_api):
    async def check(client, session) -> None:
        learner = await create_learner(client)
        url = f"/admin/learners/{learner['id']}"
        assert in_days(learner) == 365
        await log_in(client, learner["access_code"])

        async def end_access(when: datetime) -> dict:
            return (await client.patch(url, headers=ADMIN, json={"access_expires_at": when.isoformat()})).json()

        changed = await end_access(datetime.now(UTC) - timedelta(seconds=1))
        assert changed["active"] is True  # only the date was changed
        assert (await client.get("/me")).status_code == 401
        refused = await client.post("/login", json={"code": learner["access_code"]})
        assert (refused.status_code, refused.json()["detail"]) == (401, "This code has expired")

        assert in_days(await end_access(datetime.now(UTC) + timedelta(days=30))) == 30
        assert (await client.get("/me")).status_code == 200  # extended: the same login and code work again
        assert await log_in(client, learner["access_code"]) == 200

    run_with_api(check)


def test_a_new_code_lasts_a_year_again(run_with_api):
    async def check(client, session) -> None:
        learner = await create_learner(client)
        url = f"/admin/learners/{learner['id']}"
        past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        await client.patch(url, headers=ADMIN, json={"access_expires_at": past})
        replaced = (await client.post(f"{url}/code", headers=ADMIN)).json()
        assert in_days(replaced) == 365
        assert await log_in(client, replaced["access_code"]) == 200

    run_with_api(check)


def test_the_end_date_needs_a_time_zone(run_with_api):
    async def check(client, session) -> None:
        url = f"/admin/learners/{(await create_learner(client))['id']}"
        response = await client.patch(url, headers=ADMIN, json={"access_expires_at": "2030-01-01T00:00:00"})
        assert response.status_code == 422

    run_with_api(check)


def test_the_cookie_cannot_be_read_by_scripts_or_sent_by_other_sites(run_with_api):
    async def check(client, session) -> None:
        code = (await create_learner(client))["access_code"]
        cookie = (await client.post("/login", json={"code": code})).headers["set-cookie"].lower()
        assert "httponly" in cookie
        assert "samesite=lax" in cookie

    run_with_api(check)


def test_admin_needs_the_right_key(run_with_api, monkeypatch):
    async def check(client, session) -> None:
        learner = await create_learner(client)
        await log_in(client, learner["access_code"])
        assert (await client.get("/admin/learners")).status_code == 401  # being a learner is not enough
        assert (await client.get("/admin/learners", headers={"X-Admin-Key": "wrong"})).status_code == 401
        assert (await client.get("/admin/learners", headers={"X-Admin-Key": (ADMIN_KEY[:-1] + "é").encode()})).status_code == 401

        monkeypatch.setattr(settings, "admin_key", None)  # no key set: nobody is admin
        for headers in ({}, {"X-Admin-Key": ""}, {"X-Admin-Key": "None"}, ADMIN):
            assert (await client.get("/admin/learners", headers=headers)).status_code == 401

    run_with_api(check)


def test_every_learner_needs_their_own_email(run_with_api):
    async def check(client, session) -> None:
        await create_learner(client, "P01", "ana@example.com")
        for body, status in (
            ({"label": "P02"}, 422),
            ({"label": "P02", "email": None}, 422),
            ({"label": "P02", "email": "not an email"}, 422),
            ({"label": "P02", "email": "ANA@example.com"}, 409),
            ({"label": "P02", "email": "eva@example.com"}, 201),
        ):
            assert (await client.post("/admin/learners", headers=ADMIN, json=body)).status_code == status, body

    run_with_api(check)


def test_unknown_learners_are_not_found(run_with_api):
    async def check(client, session) -> None:
        assert (await client.post("/admin/learners/999999999/code", headers=ADMIN)).status_code == 404
        assert (await client.patch("/admin/learners/999999999", headers=ADMIN, json={"active": False})).status_code == 404

    run_with_api(check)
