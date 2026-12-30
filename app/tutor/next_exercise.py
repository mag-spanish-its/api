"""The tutor: the only part that knows the others. Here it finds out what a learner does next.

learner and domain (from the database) -> teacher decides -> generator of the chosen mode makes the lines -> saved
"""

from collections.abc import Mapping, Sequence
from datetime import date, datetime

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.domain.tables import Concept, Exercise, Item, ItemTarget, Section, Version
from app.generation.lines import Line, Made, SavedLine, Situation
from app.generation.modes import FALLBACK, MODES, Mode
from app.learner import bkt
from app.learner.tables import Learner, Mastery, PracticeExercise, PracticeLine
from app.pedagogy.teacher import ConceptState, Decision, Given, choose
from app.tutor.settings import load_settings

SENTENCES_TO_AVOID = 30

log = structlog.get_logger()


class NoExercise(Exception):
    """The model did not deliver, and the domain model has nothing to offer either."""


async def get_next_exercise(session: AsyncSession, learner_id: int) -> PracticeExercise | None:
    """The exercise they have not finished yet, or a new one. None = nothing to do today."""
    history = (await session.scalars(
        select(PracticeExercise).where(PracticeExercise.learner_id == learner_id).order_by(PracticeExercise.id)
    )).all()
    if history and history[-1].finished_at is None:
        return history[-1]

    today = datetime.now().date()
    mode = (await load_settings(session)).exercise_mode
    situation = await load_situation(session, learner_id, today)
    mastery = {row.concept_id: row for row in await session.scalars(
        select(Mastery).where(Mastery.learner_id == learner_id))}
    recent = [Given(exercise.kind, about(exercise), exercise.section) for exercise in history]

    async def make(name: Mode) -> tuple[Decision | None, Made | None]:
        states = concept_states(situation, mastery, history, MODES[name].first_sections(situation))
        decision = choose(states, recent, today)
        return decision, decision and await MODES[name].make(session, decision, situation)

    decision, made = await make(mode)
    if decision and not made and mode != FALLBACK:
        log.warning("fell_back", mode=mode)
        decision, made = await make(FALLBACK)
        if not made:
            raise NoExercise
    if not made:
        log.info("nothing_to_do")
        return None

    # One at a time per learner. Another request may have been faster while the model was writing.
    await session.execute(select(Learner.id).where(Learner.id == learner_id).with_for_update())
    open_exercise = await session.scalar(select(PracticeExercise).where(
        PracticeExercise.learner_id == learner_id, PracticeExercise.finished_at.is_(None)))
    if open_exercise:
        return open_exercise
    exercise = PracticeExercise(
        learner_id=learner_id, kind=decision.kind, concept_ids=list(decision.concept_ids), section=decision.section,
        reason=decision.reason, teacher=decision.teacher, mode=mode, generator=made.generator, llm_call_id=made.llm_call_id,
        domain_version=await session.scalar(select(Version.file_hash).order_by(Version.loaded_at.desc()).limit(1)),
    )
    session.add(exercise)
    await session.flush()
    session.add_all(PracticeLine(exercise_id=exercise.id, position=position, item_id=line.item_id, content=line.model_dump())
                    for position, line in enumerate(made.lines))
    await session.commit()
    log.info("exercise_made", exercise=exercise.id, kind=exercise.kind, concepts=exercise.concept_ids,
             lines=len(made.lines), generator=exercise.generator, reason=exercise.reason)
    return exercise


async def lines_of(session: AsyncSession, exercise: PracticeExercise) -> list[Line]:
    return [Line(**content) for content in await session.scalars(
        select(PracticeLine.content).where(PracticeLine.exercise_id == exercise.id).order_by(PracticeLine.position))]


async def load_situation(session: AsyncSession, learner_id: int, today: date) -> Situation:
    sections = {concept_id: section for concept_id, section in await session.execute(
        select(Concept.id, Section.position).join(Section).where(Concept.tracked, Concept.active).order_by(Concept.position)
    )}
    written = await session.scalars(
        select(PracticeLine.content["text"].astext).join(PracticeExercise)
        .where(PracticeExercise.learner_id == learner_id, PracticeLine.item_id.is_(None))
        .order_by(PracticeLine.exercise_id.desc()).limit(SENTENCES_TO_AVOID)
    )
    return Situation(learner_id, today, sections, await load_lines(session, learner_id), list(written))


async def load_lines(session: AsyncSession, learner_id: int) -> list[SavedLine]:
    """Every line with a gap for a tracked concept, and when this learner last got it.

    An A1 concept can have exercises for A2. They wait for the first section of A2."""
    last_seen = {item_id: moment for item_id, moment in await session.execute(
        select(PracticeLine.item_id, func.max(PracticeExercise.created_at))
        .join(PracticeExercise).where(PracticeExercise.learner_id == learner_id).group_by(PracticeLine.item_id)
    )}

    level_from = {level: position for level, position in await session.execute(
        select(Section.level, func.min(Section.position)).join(Concept).where(Concept.active).group_by(Section.level))}
    own = aliased(Concept)  # the concept the exercise belongs to. A gap can be about an earlier one

    concept_ids: dict[str, list[str]] = {}
    rows = {}
    for row in await session.execute(
        select(Item.id, Item.exercise_id, Item.position, Exercise.level, Section.position.label("section"), ItemTarget.concept_id)
        .join(Exercise, Item.exercise_id == Exercise.id)
        .join(own, Exercise.concept_id == own.id).join(Section, own.section_id == Section.id)
        .join(ItemTarget, ItemTarget.item_id == Item.id).join(Concept, ItemTarget.concept_id == Concept.id)
        .where(ItemTarget.position == 0, Concept.tracked, Concept.active)
        .order_by(Item.position, ItemTarget.gap)
    ):
        rows[row.id] = row
        if row.concept_id not in concept_ids.setdefault(row.id, []):
            concept_ids[row.id].append(row.concept_id)

    return [
        SavedLine(row.id, row.exercise_id, row.position, max(row.section, level_from.get(row.level, 0)), tuple(concept_ids[row.id]),
                  last_seen=local_date(last_seen[row.id]) if row.id in last_seen else None)
        for row in rows.values()
    ]


def concept_states(
    situation: Situation, mastery: Mapping[str, Mastery], history: Sequence[PracticeExercise], first_sections: Mapping[str, int]
) -> list[ConceptState]:
    """Every tracked concept in the order to teach them, with what we know about this learner."""
    exercises: dict[str, list[date]] = {}
    for exercise in history:
        if concept_id := about(exercise):
            exercises.setdefault(concept_id, []).append(local_date(exercise.created_at))

    states = []
    for concept_id, section in situation.sections.items():
        known, days = mastery.get(concept_id), exercises.get(concept_id, [])
        states.append(ConceptState(
            concept_id, section, first_sections.get(concept_id),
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
