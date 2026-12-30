"""What a learner may not look up yet, because it would give an answer away."""

import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.dictionary import plain
from app.domain.lookup import entries_with
from app.learner.tables import PracticeExercise
from app.tutor.next_exercise import lines_of


async def locked_entries(session: AsyncSession, learner_id: int) -> set[str]:
    """The dictionary entries of every word in the answers of the exercise they have not finished."""
    exercise = await session.scalar(select(PracticeExercise).where(
        PracticeExercise.learner_id == learner_id, PracticeExercise.finished_at.is_(None)))
    if not exercise:
        return set()
    answers = [answer for line in await lines_of(session, exercise) for accepted in line.answers for answer in accepted]
    words = {plain(word) for answer in answers for word in [answer.strip(), *re.findall(r"\w+", answer)]}
    return set(await session.scalars(entries_with(words)))
