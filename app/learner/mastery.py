"""The only place that changes what we think a learner knows."""

from collections.abc import Sequence
from datetime import UTC, date, datetime

from app.learner import bkt, reviews
from app.learner.tables import Mastery


def new_mastery(learner_id: int, concept_id: str) -> Mastery:
    return Mastery(learner_id=learner_id, concept_id=concept_id, p_known=bkt.START,
                   n_obs=0, n_correct=0, n_exercises=0)


def practised(mastery: Mastery, gaps: Sequence[tuple[bool, float]], today: date) -> list[tuple[float, float]]:
    """Update one concept after an exercise. gaps: right or wrong, and the guess chance, in the order answered.

    Returns the estimate before and after every gap.
    """
    changes = []
    for right, guess in gaps:
        before = mastery.p_known
        mastery.p_known = bkt.update(before, right, guess)
        mastery.n_obs += 1
        mastery.n_correct += right
        changes.append((before, mastery.p_known))
    mastery.n_exercises += 1

    if not bkt.is_mastered(mastery.p_known, mastery.n_obs, mastery.n_exercises):
        mastery.mastered_at = mastery.review_step = mastery.review_due = None
    elif mastery.mastered_at is None:
        mastery.mastered_at = datetime.now(UTC)
        mastery.review_step, mastery.review_due = reviews.first(today)
    else:
        all_right = all(right for right, _ in gaps)
        mastery.review_step, mastery.review_due = reviews.after(
            mastery.review_step, mastery.review_due, all_right, today)
    return changes
