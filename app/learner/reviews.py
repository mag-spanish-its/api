"""When a mastered concept is due for revision: each right answer in a review moves the next one further away."""

from datetime import date, timedelta

DAYS = (2, 7, 21, 60)  # starting guesses from the learner model design in Notion


def first(today: date) -> tuple[int, date]:
    """The concept was just mastered. Returns the step and the day it is due."""
    return 0, today + timedelta(days=DAYS[0])


def after(step: int, due: date, right: bool, today: date) -> tuple[int, date]:
    """A mastered concept was answered again."""
    if not right:
        return first(today)
    if today < due:  # an early answer says little about remembering
        return step, due
    step = min(step + 1, len(DAYS) - 1)
    return step, today + timedelta(days=DAYS[step])
