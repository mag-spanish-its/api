from datetime import UTC, date, datetime, timedelta

from helpers import concept, model, section, start
from sqlalchemy import update

from app.domain.tables import Concept
from app.learner.tables import Mastery

MODEL = model(section("test-1", [concept("test-a"), concept("test-b"), concept("test-c")]))


def mastery(learner_id: int, concept_id: str, p_known: float, review_due: date | None = None) -> Mastery:
    return Mastery(learner_id=learner_id, concept_id=concept_id, p_known=p_known, n_obs=8, n_correct=6, n_exercises=2,
                   mastered_at=datetime.now(UTC) if review_due else None, review_step=0 if review_due else None,
                   review_due=review_due)


def test_every_tracked_concept_is_listed_in_order(run_with_api):
    async def check(client, session) -> None:
        await start(client, session, MODEL)
        progress = (await client.get("/progress")).json()
        assert [c["id"] for c in progress["concepts"]] == ["test-a", "test-b", "test-c"]
        assert progress["summary"] == {"concepts": 3, "not_started": 3, "in_progress": 0, "mastered": 0, "due": 0}
        assert progress["concepts"][0] == {
            "id": "test-a", "title": "Título", "title_en": "Title", "section": "Sección",
            "section_en": "Section", "status": "not_started", "mastery": None, "answered": 0, "right": 0,
            "review_due": None}

    run_with_api(check)


def test_it_shows_what_the_learner_knows(run_with_api):
    async def check(client, session) -> None:
        learner_id = await start(client, session, MODEL)
        session.add_all([mastery(learner_id, "test-a", 0.98765, date.today()), mastery(learner_id, "test-b", 0.4)])
        await session.commit()
        progress = (await client.get("/progress")).json()
        a, b, _ = progress["concepts"]
        assert (a["status"], a["mastery"], a["review_due"]) == ("mastered", 0.988, date.today().isoformat())
        assert (b["status"], b["mastery"], b["review_due"]) == ("in_progress", 0.4, None)
        assert (a["answered"], a["right"]) == (8, 6)
        assert progress["summary"] == {"concepts": 3, "not_started": 1, "in_progress": 1, "mastered": 1, "due": 1}

    run_with_api(check)


def test_a_later_review_is_not_due_yet(run_with_api):
    async def check(client, session) -> None:
        learner_id = await start(client, session, MODEL)
        session.add(mastery(learner_id, "test-a", 0.98, date.today() + timedelta(days=1)))
        await session.commit()
        assert (await client.get("/progress")).json()["summary"]["due"] == 0

    run_with_api(check)


def test_learners_see_only_their_own_progress(run_with_api):
    async def check(client, session) -> None:
        first = await start(client, session, MODEL, "P01")
        session.add(mastery(first, "test-a", 0.5))
        await session.commit()
        await start(client, session, MODEL, "P02")
        assert (await client.get("/progress")).json()["summary"]["not_started"] == 3

    run_with_api(check)


def test_concepts_without_tracking_or_removed_ones_are_left_out(run_with_api):
    async def check(client, session) -> None:
        await start(client, session, MODEL)
        await session.execute(update(Concept).where(Concept.id == "test-a").values(tracked=False))
        await session.execute(update(Concept).where(Concept.id == "test-b").values(active=False))
        await session.commit()
        assert [c["id"] for c in (await client.get("/progress")).json()["concepts"]] == ["test-c"]

    run_with_api(check)
