from datetime import date, timedelta

from helpers import concept, exercise, item, model, section, start
from sqlalchemy import func, select

from app.learner import bkt
from app.learner.tables import Attempt, Evidence, Mastery, PracticeExercise, PracticeLine

LONG = "Mi gato duerme en la cocina."


MODEL = model(section("test-1", [
    concept("test-a", exercise("test-p1-1", [
        item("test-p1-1-1", "Yo ___ y tú ___.", [["soy"], ["eres"]], [["test-a"], ["test-b"]]),
        item("test-p1-1-2", "Escribe: ___", [[LONG]], [["test-a"]]),
        item("test-p1-1-3", "Hablo ___.", [["inglés"]], [["test-a"]]),
        item("test-p1-1-4", "Vocabulario ___ ___.", [["mesa"], ["soy"]], [[], ["test-a"]])]),
            exercise("test-p1-3", [item(f"test-p1-3-{n}", "Yo ___.", [["soy"]], [["test-a"]]) for n in range(1, 4)])),
    concept("test-b", exercise("test-p1-2", [
        item("test-p1-2-1", "___ libro", [["el"]], [["test-b"]], options=["el", "la", "los", "las"])])),
]))


async def first_exercise(client, session, label="P01") -> dict:
    """The first exercise of a new learner: the four lines of p1-1 and one of p1-3."""
    await start(client, session, MODEL, label)
    return (await client.get("/exercises/next")).json()


async def submit(client, given: dict, answers: list):
    return await client.post(f"/exercises/{given['id']}/answers", json={"answers": answers})


ANSWERS = [["soy", "es"], ["Mi gato duerme en el sofá."], ["Ingles"], ["silla", " Soy "]]


async def first_result(client, session) -> tuple[dict, dict]:
    given = await first_exercise(client, session)
    by_id = dict(zip(["test-p1-1-1", "test-p1-1-2", "test-p1-1-3", "test-p1-1-4"], ANSWERS))
    answers = [by_id.get(line["id"], ["soy"]) for line in given["lines"]]
    response = await submit(client, given, answers)
    assert response.status_code == 200, response.text
    return given, response.json()


def test_every_gap_is_checked(run_with_api):
    async def check(client, session) -> None:
        given, result = await first_result(client, session)
        assert result["id"] == given["id"]
        lines = {line["id"]: line for line in result["lines"]}
        assert [line["id"] for line in result["lines"]] == [line["id"] for line in given["lines"]]
        assert lines["test-p1-1-1"] == {
            "id": "test-p1-1-1", "text": "Yo ___ y tú ___.", "text_en": "English",
            "gaps": [{"typed": "soy", "verdict": "right", "expected": "soy", "issues": []},
                     {"typed": "es", "verdict": "wrong", "expected": "eres", "issues": []}], "words": []}
        assert lines["test-p1-1-2"]["gaps"][0]["verdict"] == "unsure"
        assert lines["test-p1-1-3"]["gaps"] == [
            {"typed": "Ingles", "verdict": "right", "expected": "inglés",
             "issues": [{"kind": "accent", "typed": "Ingles", "expected": "inglés"}]}]

    run_with_api(check)


def test_mastery_changes_by_concept(run_with_api):
    async def check(client, session) -> None:
        _, result = await first_result(client, session)
        p_a = bkt.START  # soy, inglés, soy of p1-1-4 and soy of p1-3; the unsure one does not count
        for _ in range(4):
            p_a = bkt.update(p_a, True, 0.10)
        a, b = result["concepts"]
        assert (a["id"], a["before"], a["after"], a["mastered"]) == ("test-a", bkt.START, round(p_a, 3), False)
        assert (b["id"], b["after"]) == ("test-b", round(bkt.update(bkt.START, False, 0.10), 3))
        assert (a["title"], a["explanation"], a["explanation_en"]) == ("Título", "Así.", "Like this.")

        saved = await session.get(Mastery, (await session.scalar(select(Mastery.learner_id)), "test-a"))
        assert saved.p_known == p_a
        assert saved.n_exercises == 1

    run_with_api(check)


def test_everything_is_saved_as_typed_and_traceable(run_with_api):
    async def check(client, session) -> None:
        given, _ = await first_result(client, session)
        attempt = await session.scalar(select(Attempt).join(PracticeLine).where(PracticeLine.item_id == "test-p1-1-4"))
        assert attempt.answers == ["silla", " Soy "]
        assert [gap["verdict"] for gap in attempt.results] == ["wrong", "right"]
        assert attempt.results[0]["checker"] == "check-1"
        assert attempt.exercise_id == given["id"]

        evidence = list(await session.scalars(select(Evidence).where(Evidence.attempt_id == attempt.id)))
        assert [(e.gap, e.concept_id, e.correct, e.guess, e.params_version) for e in evidence] == [
            (1, "test-a", True, 0.10, "bkt-1")]  # the first gap practises only vocabulary
        unsure = await session.scalar(select(Attempt.id).join(PracticeLine).where(PracticeLine.item_id == "test-p1-1-2"))
        assert await session.scalar(select(func.count()).where(Evidence.attempt_id == unsure)) == 0

    run_with_api(check)


def test_the_next_exercise_comes_after_the_answers(run_with_api):
    async def check(client, session) -> None:
        given, _ = await first_result(client, session)
        following = (await client.get("/exercises/next")).json()
        assert following["id"] != given["id"]
        result = (await submit(client, following, [["el"] for _ in following["lines"]])).json()
        assert result["lines"][0]["gaps"][0]["verdict"] == "right"
        assert 0.25 in list(await session.scalars(select(Evidence.guess)))  # picked from four

    run_with_api(check)


def test_sending_the_answers_twice_counts_once(run_with_api):
    async def check(client, session) -> None:
        given, result = await first_result(client, session)
        count = select(func.count()).select_from(Evidence)
        before = await session.scalar(count)
        again = await submit(client, given, [["x"] * line["gaps"] for line in given["lines"]])
        assert (again.status_code, again.json()) == (200, result)
        assert await session.scalar(count) == before

    run_with_api(check)


def test_the_answers_must_fit_the_exercise(run_with_api):
    async def check(client, session) -> None:
        given = await first_exercise(client, session)
        right_size = [["x"] * line["gaps"] for line in given["lines"]]
        for answers in ([], right_size[:-1], [*right_size, ["x"]], [["x"], *right_size[1:]], "soy", [["x" * 501]]):
            response = await submit(client, given, answers)
            assert response.status_code == 422, answers
        assert await session.scalar(select(func.count()).select_from(Attempt)) == 0
        assert (await client.get("/exercises/next")).json() == given

    run_with_api(check)


def test_only_your_own_exercises(run_with_api):
    async def check(client, session) -> None:
        theirs = await first_exercise(client, session, "P01")
        await first_exercise(client, session, "P02")
        assert (await submit(client, theirs, [["x"] * line["gaps"] for line in theirs["lines"]])).status_code == 404
        assert (await submit(client, {"id": 999999999}, [])).status_code == 404
        assert await session.scalar(select(PracticeExercise.finished_at).where(PracticeExercise.id == theirs["id"])) is None

    run_with_api(check)


def test_a_mastered_concept_gets_a_review_date(run_with_api):
    async def check(client, session) -> None:
        given = await first_exercise(client, session)
        key = {"test-p1-1-1": ["soy", "eres"], "test-p1-1-2": [LONG], "test-p1-1-3": ["inglés"],
               "test-p1-1-4": ["mesa", "soy"], "test-p1-2-1": ["el"]}
        for _ in range(3):
            result = (await submit(client, given, [key.get(line["id"], ["soy"]) for line in given["lines"]])).json()
            response = await client.get("/exercises/next")
            if response.status_code == 204:
                break
            given = response.json()
        row = await session.scalar(select(Mastery).where(Mastery.concept_id == "test-a"))
        assert row.mastered_at is not None
        assert row.review_due == date.today() + timedelta(days=2)
        assert next(c for c in result["concepts"] if c["id"] == "test-a")["mastered"] is True

    run_with_api(check)
