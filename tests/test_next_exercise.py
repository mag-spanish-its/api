from datetime import UTC, date, datetime, timedelta

from helpers import concept, exercise, item, model, section, start
from sqlalchemy import func, select, update

from app.learner.tables import Mastery, PracticeExercise, PracticeLine


def lines(id: str, concept_id: str, count: int, level: str = "A1", **more) -> dict:
    return exercise(id, [item(f"{id}-{n}", f"Frase {n} ___.", [[f"secreto{n}"]], [[concept_id]], **more)
                         for n in range(1, count + 1)], level)


MODEL = model(
    section("test-1", [concept("test-a", lines("test-p1-1", "test-a", 7, options=["uno", "dos"], hint="pista")),
                       concept("test-b", lines("test-p1-2", "test-b", 5))]),
    section("test-2", [concept("test-c", lines("test-p2-1", "test-c", 5))]),
)


async def next_exercise(client) -> dict:
    response = await client.get("/exercises/next")
    assert response.status_code == 200, response.text
    return response.json()


async def finish(session, given: dict) -> None:
    """Only what the next exercise needs. The answers have their own tests."""
    await session.execute(update(PracticeExercise).where(PracticeExercise.id == given["id"])
                          .values(finished_at=datetime.now(UTC)))
    await session.commit()


def keys(value) -> set[str]:
    if isinstance(value, dict):
        return set(value).union(*map(keys, value.values()))
    return set().union(*map(keys, value)) if isinstance(value, list) else set()


def test_the_first_exercise_introduces_the_first_concept(run_with_api):
    async def check(client, session) -> None:
        await start(client, session, MODEL)
        given = await next_exercise(client)
        assert given["kind"] == "new"
        assert given["concepts"] == [{"id": "test-a", "title": "Título", "title_en": "Title",
                                      "explanation": "Así.", "explanation_en": "Like this."}]
        assert [line["id"] for line in given["lines"]] == [f"test-p1-1-{n}" for n in range(1, 6)]
        assert given["lines"][0] == {
            "id": "test-p1-1-1", "type": "fill", "instruction": "Completa.", "instruction_en": "Complete.",
            "example": None, "example_en": None, "word_bank": None, "options": ["uno", "dos"],
            "text": "Frase 1 ___ (pista).", "gaps": 1, "words": []}

    run_with_api(check)


def test_the_answers_are_not_given_away(run_with_api):
    async def check(client, session) -> None:
        await start(client, session, MODEL)
        response = await client.get("/exercises/next")
        assert not keys(response.json()) & {"answers", "text_en", "rules"}
        assert "secreto" not in response.text

    run_with_api(check)


def test_the_same_exercise_stays_until_it_is_finished(run_with_api):
    async def check(client, session) -> None:
        await start(client, session, MODEL)
        first = await next_exercise(client)
        assert await next_exercise(client) == first

        await finish(session, first)
        second = await next_exercise(client)
        assert second["id"] != first["id"]
        assert [c["id"] for c in second["concepts"]] == ["test-b"]
        assert await session.scalar(select(func.count()).select_from(PracticeExercise)) == 2

    run_with_api(check)


def test_seen_lines_are_not_given_again(run_with_api):
    async def check(client, session) -> None:
        await start(client, session, MODEL)
        seen = []
        for _ in range(3):
            given = await next_exercise(client)
            seen += [line["id"] for line in given["lines"]]
            await finish(session, given)
        assert len(seen) == len(set(seen)) == 12  # a: 5, b: 5, and then the last two of a

    run_with_api(check)


def test_learners_do_not_share_exercises(run_with_api):
    async def check(client, session) -> None:
        await start(client, session, MODEL, "P01")
        first = await next_exercise(client)
        await finish(session, first)
        await start(client, session, MODEL, "P02")
        other = await next_exercise(client)
        assert other["id"] != first["id"]
        assert other["lines"] == first["lines"]  # they start at the beginning too

    run_with_api(check)


def test_a_mastered_concept_comes_back_as_a_recap(run_with_api):
    async def check(client, session) -> None:
        learner_id = await start(client, session, MODEL)
        session.add(Mastery(learner_id=learner_id, concept_id="test-b", p_known=0.98, n_obs=6, n_correct=6, n_exercises=2,
                            mastered_at=datetime.now(UTC), review_due=date.today() - timedelta(days=3)))
        await session.commit()
        given = await next_exercise(client)
        assert given["kind"] == "recap"
        assert given["concepts"] == [{"id": "test-b", "title": "Título", "title_en": "Title",
                                      "explanation": None, "explanation_en": None}]  # no help before a recap
        assert {line["id"][:9] for line in given["lines"]} == {"test-p1-2"}

    run_with_api(check)


def test_there_may_be_nothing_to_do_today(run_with_api):
    async def check(client, session) -> None:
        learner_id = await start(client, session, MODEL)
        for id in ("test-a", "test-b", "test-c"):
            session.add(Mastery(learner_id=learner_id, concept_id=id, p_known=0.98, n_obs=6, n_correct=6, n_exercises=2,
                                mastered_at=datetime.now(UTC), review_due=date.today() + timedelta(days=1)))
        await session.commit()
        response = await client.get("/exercises/next")
        assert (response.status_code, response.content) == (204, b"")

    run_with_api(check)


def test_harder_exercises_wait_for_the_sections_of_their_level(run_with_api):
    async def check(client, session) -> None:
        both = concept("test-a", lines("test-p1-1", "test-a", 5, level="A2"), lines("test-p1-2", "test-a", 5))
        learner_id = await start(client, session, model(section("test-1", [both]), section("test-2", [
            concept("test-b", lines("test-p2-1", "test-b", 5, level="A2"))], level="A2")))
        given = await next_exercise(client)
        assert {line["id"][:9] for line in given["lines"]} == {"test-p1-2"}
        await finish(session, given)
        saved = await next_exercise(client)  # test-a has nothing left for A1
        assert [c["id"] for c in saved["concepts"]] == ["test-b"]
        saved = await session.get(PracticeExercise, saved["id"])
        assert (saved.learner_id, saved.section) == (learner_id, 1)

    run_with_api(check)


def test_why_and_how_it_was_made_is_saved(run_with_api):
    async def check(client, session) -> None:
        learner_id = await start(client, session, MODEL)
        given = await next_exercise(client)
        saved = await session.get(PracticeExercise, given["id"])
        assert (saved.learner_id, saved.kind, saved.concept_ids, saved.section) == (learner_id, "new", ["test-a"], 0)
        assert (saved.teacher, saved.mode, saved.generator, saved.domain_version) == ("teacher-1", "domain", "saved-2", "v1")
        assert (saved.llm_call_id, saved.finished_at) == (None, None)
        assert given["generator"] == "saved-2"
        assert saved.reason == given["reason"] == "next topic, 0 others in progress"
        lines = await session.scalars(select(PracticeLine.item_id).where(PracticeLine.exercise_id == saved.id)
                                      .order_by(PracticeLine.position))
        assert list(lines) == [line["id"] for line in given["lines"]]

    run_with_api(check)
