"""Which vocabulary words a learner has met. Meeting a word is not knowing it: that needs evidence of its own."""

from collections.abc import Mapping
from datetime import datetime

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.learner.tables import LearnerWord


async def meet(session: AsyncSession, learner_id: int, exercise_id: int, lines: Mapping[str, int], now: datetime) -> int:
    """lines: for every word, in how many lines of the exercise it was. Returns how many words were new."""
    if not lines:
        return 0
    statement = insert(LearnerWord).values([
        {"learner_id": learner_id, "word_id": word_id, "first_exercise_id": exercise_id,
         "first_met_at": now, "last_met_at": now, "times_met": times}
        for word_id, times in lines.items()
    ])
    first_exercises = await session.scalars(statement.on_conflict_do_update(
        index_elements=[LearnerWord.learner_id, LearnerWord.word_id],
        set_={"times_met": LearnerWord.times_met + statement.excluded.times_met, "last_met_at": now},
    ).returning(LearnerWord.first_exercise_id))
    return list(first_exercises).count(exercise_id)
