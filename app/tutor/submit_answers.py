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
from app.learner import bkt, words
from app.learner.mastery import new_mastery, practised
from app.learner.tables import Attempt, Evidence, Learner, Mastery, PracticeExercise
from app.tutor.next_exercise import lines_of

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

    lines = await lines_of(session, exercise)
    if [len(line) for line in answers] != [len(line.answers) for line in lines]:
        raise DoesNotFit

    verdicts = []
    evidence: dict[str, list[Evidence]] = defaultdict(list)  # by concept
    for position, (line, typed) in enumerate(zip(lines, answers)):
        results = [check_gap(answer, accepted, line.choices) for answer, accepted in zip(typed, line.answers)]
        attempt = Attempt(id=uuid4(), learner_id=learner_id, exercise_id=exercise.id, position=position, answers=list(typed),
                          results=[asdict(result) for result in results])
        session.add(attempt)
        for gap, (result, concept_id) in enumerate(zip(results, line.concept_ids)):
            verdicts.append(result.verdict)
            if concept_id and result.verdict != "unsure":
                evidence[concept_id].append(Evidence(
                    attempt_id=attempt.id, learner_id=learner_id, concept_id=concept_id, gap=gap,
                    correct=result.verdict == "right", guess=bkt.guess_chance(line.answers[gap], line.choices),
                    params_version=bkt.VERSION))
    exercise.finished_at = datetime.now(UTC)
    await session.flush()  # the attempts first, because evidence refers to them

    log.info("exercise_answered", exercise=exercise.id, kind=exercise.kind,
             **{verdict: verdicts.count(verdict) for verdict in ("right", "wrong", "unsure")})
    for concept_id, gaps in evidence.items():
        await save_evidence(session, learner_id, concept_id, gaps)

    in_lines = Counter(word_id for line in lines for word_id in line.word_ids)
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
