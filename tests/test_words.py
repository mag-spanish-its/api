from helpers import concept, exercise, item, model, section, start, word
from sqlalchemy import func, select

from app.learner.tables import LearnerWord


def lines(id: str, *words: list) -> dict:
    return exercise(id, [item(f"{id}-{n}", "Yo ___.", [["soy"]], [["test-a"]], in_line) for n, in_line in enumerate(words, 1)])


MODEL = model(section("test-1", [concept(
    "test-a", lines("test-p1-1", ["mesa", "casa"], ["mesa"], [], [], []), lines("test-p1-2", ["perro", "mesa"], [], [], [], []))],
    words=[word("mesa", "la mesa", "table"), word("casa", "la casa", "house"), word("perro", "el perro", "dog")],
))


async def do_exercise(client, answer="soy") -> dict:
    given = (await client.get("/exercises/next")).json()
    url, body = f"/exercises/{given['id']}/answers", {"answers": [[answer] for _ in given["lines"]]}
    result = await client.post(url, json=body)
    assert (await client.post(url, json=body)).json() == result.json()  # sent twice
    return result.json()


async def met(client) -> dict[str, int]:
    return {word["id"]: word["times_met"] for word in (await client.get("/words")).json()}


def test_words_are_met_by_answering_not_by_looking(run_with_api):
    async def check(client, session) -> None:
        await start(client, session, MODEL)
        await client.get("/exercises/next")
        assert await met(client) == {}
        await do_exercise(client)
        assert await met(client) == {"mesa": 2, "casa": 1}  # once per line, also when sent twice

    run_with_api(check)


def test_a_wrong_answer_is_a_meeting_too(run_with_api):
    async def check(client, session) -> None:
        await start(client, session, MODEL)
        await do_exercise(client, answer="no sé")
        assert await met(client) == {"mesa": 2, "casa": 1}

    run_with_api(check)


def test_the_result_shows_only_the_new_words(run_with_api):
    async def check(client, session) -> None:
        await start(client, session, MODEL)
        assert (await do_exercise(client))["new_words"] == [
            {"id": "mesa", "es": "la mesa", "en": "table"}, {"id": "casa", "es": "la casa", "en": "house"}]
        assert (await do_exercise(client))["new_words"] == [{"id": "perro", "es": "el perro", "en": "dog"}]
        assert await met(client) == {"mesa": 3, "casa": 1, "perro": 1}

    run_with_api(check)


def test_it_is_saved_when_and_where_a_word_came_first(run_with_api):
    async def check(client, session) -> None:
        await start(client, session, MODEL)
        first, second = await do_exercise(client), await do_exercise(client)
        mesa = await session.scalar(select(LearnerWord).where(LearnerWord.word_id == "mesa"))
        assert mesa.first_exercise_id == first["id"] != second["id"]
        assert mesa.first_met_at < mesa.last_met_at

        listed = (await client.get("/words")).json()
        assert [word["id"] for word in listed] == ["perro", "mesa", "casa"]  # the newest first, then as in the domain model
        assert set(listed[0]) == {"id", "es", "en", "times_met", "first_met_at", "last_met_at"}

    run_with_api(check)


def test_learners_have_their_own_words(run_with_api):
    async def check(client, session) -> None:
        await start(client, session, MODEL, "P01")
        await do_exercise(client)
        await start(client, session, MODEL, "P02")
        assert await met(client) == {}
        await do_exercise(client)
        assert await session.scalar(select(func.count()).select_from(LearnerWord)) == 4

    run_with_api(check)


def test_progress_counts_the_words(run_with_api):
    async def check(client, session) -> None:
        await start(client, session, MODEL)
        assert (await client.get("/progress")).json()["words"] == {"all": 4, "introduced": 0}  # test-a lists one too
        await do_exercise(client)
        assert (await client.get("/progress")).json()["words"] == {"all": 4, "introduced": 2}

    run_with_api(check)
