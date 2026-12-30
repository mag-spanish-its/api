"""Save everything a learner did and knows, and go back to it later.

A checkpoint holds the rows as they are, with their ids. Not in it, and not changed by loading one: who the learner is,
their logins, and the calls to models with their costs.
"""

import structlog
from sqlalchemy import bindparam, delete, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.learner.tables import (
    Attempt, Checkpoint, Evidence, Explanation, Learner, LearnerWord, Mastery, PracticeExercise, PracticeLine, Report,
)

# In the order in which they refer to each other. A test fails when a new table is missing here
STATE = [model.__table__ for model in
         (PracticeExercise, PracticeLine, Attempt, Explanation, Report, Evidence, Mastery, LearnerWord)]
OF_LEARNER = {"practice_lines": "exercise_id IN (SELECT id FROM app.practice_exercises WHERE learner_id = :learner_id)"}

log = structlog.get_logger()


async def save(session: AsyncSession, learner_id: int, name: str, automatic: bool = False) -> Checkpoint:
    state = {}
    for table in STATE:
        rows = text(f"SELECT coalesce(jsonb_agg(t), '[]') FROM {table.fullname} t WHERE {where(table)}")
        state[table.name] = await session.scalar(rows, {"learner_id": learner_id})
    checkpoint = Checkpoint(learner_id=learner_id, name=name, automatic=automatic, state=state)
    session.add(checkpoint)
    await session.flush()
    log.info("checkpoint_saved", learner=learner_id, checkpoint=checkpoint.id, automatic=automatic)
    return checkpoint


async def load(session: AsyncSession, checkpoint: Checkpoint) -> None:
    """Raises an IntegrityError when the tables have changed too much since it was saved."""
    learner_id, state = checkpoint.learner_id, checkpoint.state
    await start_over(session, learner_id, "Before undoing" if checkpoint.automatic else f"Before loading {checkpoint.name}")
    for table in STATE:
        insert = text(f"INSERT INTO {table.fullname} SELECT * FROM jsonb_populate_recordset(NULL::{table.fullname}, :rows)")
        await session.execute(insert.bindparams(bindparam("rows", type_=JSONB)), {"rows": state.get(table.name, [])})
    log.info("checkpoint_loaded", learner=learner_id, checkpoint=checkpoint.id)


async def start_over(session: AsyncSession, learner_id: int, undo_name: str = "Before starting over") -> None:
    """Removes everything the learner did. What was there is kept in one automatic checkpoint, instead of the last one."""
    await session.execute(select(Learner.id).where(Learner.id == learner_id).with_for_update())  # nothing in between
    await session.execute(delete(Checkpoint).where(Checkpoint.learner_id == learner_id, Checkpoint.automatic))
    await save(session, learner_id, undo_name, automatic=True)
    for table in reversed(STATE):
        await session.execute(text(f"DELETE FROM {table.fullname} t WHERE {where(table)}"), {"learner_id": learner_id})
    log.info("started_over", learner=learner_id)


def where(table) -> str:
    return OF_LEARNER.get(table.name, "learner_id = :learner_id")
