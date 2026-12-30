"""The tutor, third part: what happens when a learner asks why their answer was wrong."""

import structlog
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.tables import Concept
from app.explaining.modes import EXPLANATION_MODES, FALLBACK, Mistake
from app.generation.lines import Line
from app.learner.tables import Attempt, Explanation, PracticeLine
from app.tutor.settings import load_settings
from app.tutor.submit_answers import NotFound

log = structlog.get_logger()


class NothingToExplain(Exception):
    """The line was answered right."""


async def explain_mistake(session: AsyncSession, learner_id: int, exercise_id: int, position: int) -> Explanation:
    """The explanation they already got for this line, or a new one."""
    row = (await session.execute(
        select(Attempt, PracticeLine.content).join(PracticeLine)
        .where(Attempt.learner_id == learner_id, Attempt.exercise_id == exercise_id, Attempt.position == position)
    )).one_or_none()
    if row is None:
        raise NotFound
    attempt, line = row[0], Line(**row[1])
    wrong_gaps = [gap for gap, result in enumerate(attempt.results) if result["verdict"] != "right"]
    if not wrong_gaps:
        raise NothingToExplain

    # When a model did not deliver, they got our explanation instead. Then asking again tries the model again.
    earlier = await session.scalar(
        select(Explanation).where(Explanation.attempt_id == attempt.id,
                                  or_(Explanation.mode == FALLBACK, Explanation.llm_call_id.is_not(None)))
        .order_by(Explanation.id).limit(1))
    if earlier:
        return earlier

    # A gap that only practises vocabulary has no concept. Then those of the whole line are the best we have.
    concept_ids = {line.concept_ids[gap] for gap in wrong_gaps} - {None} or set(line.concept_ids) - {None}
    concepts = (await session.scalars(select(Concept).where(Concept.id.in_(concept_ids)).order_by(Concept.position))).all()
    mistake = Mistake(line, attempt.answers, wrong_gaps, concepts, learner_id)

    mode = (await load_settings(session)).explanation_mode
    explained = await EXPLANATION_MODES[mode].explain(session, mistake)
    if explained is None:
        log.warning("fell_back", mode=mode)
        explained = await EXPLANATION_MODES[FALLBACK].explain(session, mistake)
    explanation = Explanation(attempt_id=attempt.id, learner_id=learner_id, mode=mode, explainer=explained.explainer,
                              llm_call_id=explained.llm_call_id, text=explained.text)
    session.add(explanation)
    await session.commit()
    log.info("mistake_explained", exercise=exercise_id, line=position, explainer=explanation.explainer)
    return explanation
