"""The tutor: the only part that knows the others. Here it finds out what a learner does next.

learner and domain (from the database) -> teacher decides -> generator picks the lines -> saved
"""

from collections.abc import Sequence
from datetime import date, datetime

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.tables import Concept, Exercise, Item, ItemTarget, Lesson
from app.generation import saved_lines
from app.learner import bkt
from app.learner.tables import Learner, Mastery, PracticeExercise, PracticeLine
from app.pedagogy.teacher import ConceptState, Given, choose

log = structlog.get_logger()


async def get_next_exercise(session: AsyncSession, learner_id: int) -> PracticeExercise | None:
    """The exercise they have not finished yet, or a new one. None = nothing to do today."""
    # One at a time per learner, so that two requests at once do not make two exercises.
    await session.execute(select(Learner.id).where(Learner.id == learner_id).with_for_update())
    history = (await session.scalars(
        select(PracticeExercise).where(PracticeExercise.learner_id == learner_id).order_by(PracticeExercise.id)
    )).all()
    if history and history[-1].finished_at is None:
        return history[-1]

    today = datetime.now().date()
    lines = await load_lines(session, learner_id)
    concepts = await load_concepts(session, learner_id, history, saved_lines.first_lessons(lines, today))
    recent = [Given(exercise.kind, about(exercise), exercise.lesson) for exercise in history]

    decision = choose(concepts, recent, today)
    if decision is None:
        log.info("nothing_to_do")
        return None
    picked = saved_lines.pick_lines(decision, lines, today)
    if not picked:
        log.warning("no_lines_for_decision", kind=decision.kind, concepts=decision.concept_ids)
        return None

    exercise = PracticeExercise(
        learner_id=learner_id, kind=decision.kind, concept_ids=list(decision.concept_ids), lesson=decision.lesson,
        reason=decision.reason, teacher=decision.teacher, generator=saved_lines.VERSION,
    )
    session.add(exercise)
    await session.flush()
    session.add_all(PracticeLine(exercise_id=exercise.id, position=position, item_id=line.id)
                    for position, line in enumerate(picked))
    await session.commit()
    log.info("exercise_made", exercise=exercise.id, kind=exercise.kind, concepts=exercise.concept_ids,
             lines=len(picked), reason=exercise.reason)
    return exercise


async def load_lines(session: AsyncSession, learner_id: int) -> list[saved_lines.Line]:
    """Every line with a gap for a tracked concept, and when this learner last got it."""
    last_seen = {item_id: moment for item_id, moment in await session.execute(
        select(PracticeLine.item_id, func.max(PracticeExercise.created_at))
        .join(PracticeExercise).where(PracticeExercise.learner_id == learner_id).group_by(PracticeLine.item_id)
    )}

    concept_ids: dict[str, list[str]] = {}
    rows = {}
    for row in await session.execute(
        select(Item.id, Item.exercise_id, Item.position, Lesson.position.label("lesson"), ItemTarget.concept_id)
        .join(Exercise, Item.exercise_id == Exercise.id).join(Lesson)
        .join(ItemTarget, ItemTarget.item_id == Item.id).join(Concept, ItemTarget.concept_id == Concept.id)
        .where(ItemTarget.position == 0, Concept.tracked, Concept.active, Exercise.active, Item.active)
        .order_by(Item.position, ItemTarget.gap)
    ):
        rows[row.id] = row
        if row.concept_id not in concept_ids.setdefault(row.id, []):
            concept_ids[row.id].append(row.concept_id)

    return [
        saved_lines.Line(row.id, row.exercise_id, row.position, row.lesson, tuple(concept_ids[row.id]),
                         in_test="-test" in row.exercise_id,
                         last_seen=local_date(last_seen[row.id]) if row.id in last_seen else None)
        for row in rows.values()
    ]


async def load_concepts(
    session: AsyncSession, learner_id: int, history: Sequence[PracticeExercise], first_lessons: dict[str, int]
) -> list[ConceptState]:
    """Every tracked concept in book order, with what we know about this learner."""
    mastery = {row.concept_id: row for row in await session.scalars(
        select(Mastery).where(Mastery.learner_id == learner_id))}
    exercises: dict[str, list[date]] = {}
    for exercise in history:
        if concept_id := about(exercise):
            exercises.setdefault(concept_id, []).append(local_date(exercise.created_at))

    states = []
    for concept_id, lesson in await session.execute(
        select(Concept.id, Lesson.position).join(Lesson).where(Concept.tracked, Concept.active).order_by(Concept.position)
    ):
        known, days = mastery.get(concept_id), exercises.get(concept_id, [])
        states.append(ConceptState(
            concept_id, lesson, first_lessons.get(concept_id),
            gaps=known.n_obs if known else 0, exercises=len(days), last_exercise=days[-1] if days else None,
            p_known=known.p_known if known else bkt.START, mastered=bool(known and known.mastered_at),
            review_due=known.review_due if known else None,
        ))
    return states


def about(exercise: PracticeExercise) -> str | None:
    """The one concept an exercise is about; a recap has none."""
    return None if exercise.kind == "recap" else exercise.concept_ids[0]


def local_date(moment: datetime) -> date:
    return moment.astimezone().date()
