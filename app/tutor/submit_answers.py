"""The tutor, second half: what happens when a learner answers an exercise.

answers -> checker -> evidence for the main concept of every gap -> mastery, and the words they met -> all saved together
"""

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from uuid import uuid4

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.checking.check_answer import check_gap
from app.domain.tables import Book, Concept, Exercise, Item, ItemTarget, ItemWord, Lesson
from app.learner import bkt, words
from app.learner.mastery import new_mastery, practised
from app.learner.tables import Attempt, Evidence, Learner, Mastery, PracticeExercise, PracticeLine

log = structlog.get_logger()


class NotFound(Exception):
    """This learner has no such exercise."""


class DoesNotFit(Exception):
    """The answers do not match the lines and gaps of the exercise."""


async def submit_answers(
    session: AsyncSession, learner_id: int, exercise_id: int, answers: Sequence[Sequence[str]]
) -> PracticeExercise:
    """answers: for every line, in the order shown, one text per gap. A finished exercise stays as it is."""
    await session.execute(select(Learner.id).where(Learner.id == learner_id).with_for_update())  # one at a time
    exercise = await session.get(PracticeExercise, exercise_id)
    if exercise is None or exercise.learner_id != learner_id:
        raise NotFound
    if exercise.finished_at:  # sent twice, for example after a lost connection
        return exercise

    lines = (await session.execute(
        select(Item, Exercise.word_bank, Book.file_hash)
        .join(PracticeLine, PracticeLine.item_id == Item.id)
        .join(Exercise, Item.exercise_id == Exercise.id)
        .join(Lesson, Exercise.lesson_id == Lesson.id).join(Book, Lesson.book_id == Book.id)
        .where(PracticeLine.exercise_id == exercise.id).order_by(PracticeLine.position)
    )).all()
    if [len(line) for line in answers] != [len(item.answers) for item, _, _ in lines]:
        raise DoesNotFit
    item_ids = [item.id for item, _, _ in lines]
    concepts = await main_concepts(session, item_ids)

    verdicts = []
    evidence: dict[str, list[Evidence]] = defaultdict(list)  # by concept
    for (item, word_bank, file_hash), typed in zip(lines, answers):
        choices = item.options or word_bank or []
        results = [check_gap(answer, accepted, choices) for answer, accepted in zip(typed, item.answers)]
        attempt = Attempt(id=uuid4(), learner_id=learner_id, exercise_id=exercise.id, item_id=item.id, answers=list(typed),
                          results=[asdict(result) for result in results], domain_version=file_hash)
        session.add(attempt)
        for gap, result in enumerate(results):
            verdicts.append(result.verdict)
            concept_id = concepts.get((item.id, gap))
            if concept_id and result.verdict != "unsure":
                evidence[concept_id].append(Evidence(
                    attempt_id=attempt.id, learner_id=learner_id, concept_id=concept_id, gap=gap,
                    correct=result.verdict == "right", guess=bkt.guess_chance(item.answers[gap], choices),
                    params_version=bkt.VERSION))
    exercise.finished_at = datetime.now(UTC)
    await session.flush()  # the attempts first, because evidence refers to them

    log.info("exercise_answered", exercise=exercise.id, kind=exercise.kind,
             **{verdict: verdicts.count(verdict) for verdict in ("right", "wrong", "unsure")})
    for concept_id, gaps in evidence.items():
        await save_evidence(session, learner_id, concept_id, gaps)

    in_lines = Counter(await session.scalars(select(ItemWord.word_id).where(ItemWord.item_id.in_(item_ids))))
    new = await words.meet(session, learner_id, exercise.id, in_lines, exercise.finished_at)
    log.info("words_met", words=len(in_lines), new=new)
    await session.commit()
    return exercise


async def save_evidence(session: AsyncSession, learner_id: int, concept_id: str, gaps: list[Evidence]) -> None:
    """Update the mastery of one concept, and save how every gap changed it."""
    mastery = await session.get(Mastery, (learner_id, concept_id))
    if mastery is None:
        mastery = new_mastery(learner_id, concept_id)
        session.add(mastery)
    changes = practised(mastery, [(gap.correct, gap.guess) for gap in gaps], datetime.now().date())
    for gap, (before, after) in zip(gaps, changes):
        gap.p_before, gap.p_after = before, after
    session.add_all(gaps)
    log.info("mastery_updated", concept=concept_id, before=round(gaps[0].p_before, 3), after=round(gaps[-1].p_after, 3),
             mastered=mastery.mastered_at is not None, review=str(mastery.review_due or ""))


async def main_concepts(session: AsyncSession, item_ids: list[str]) -> dict[tuple[str, int], str]:
    """The tracked concept that each gap counts for. Gaps that practise only vocabulary have none."""
    return {(item_id, gap): concept_id for item_id, gap, concept_id in await session.execute(
        select(ItemTarget.item_id, ItemTarget.gap, ItemTarget.concept_id)
        .join(Concept, ItemTarget.concept_id == Concept.id)
        .where(ItemTarget.item_id.in_(item_ids), ItemTarget.position == 0, Concept.tracked)
    )}
