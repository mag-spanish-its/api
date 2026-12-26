"""The first generator: makes an exercise out of lines saved from the textbook, word for word.

The teacher says which concept, this picks the lines. A later generator can write new ones for the same decision.
There is no chance involved: the same input always gives the same exercise.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from app.pedagogy.teacher import Decision

VERSION = "saved-1"  # saved with every exercise; change it when the same input would give another one

LINES = 5
COMES_BACK = timedelta(days=14)  # until then a line is not used again, except in a recap


@dataclass(frozen=True)
class Line:
    """One item of a book exercise, with at least one gap for a tracked concept."""

    id: str
    exercise_id: str
    position: int  # in the whole book
    lesson: int  # counted through the whole book
    concept_ids: tuple[str, ...]  # the main concepts of its gaps
    in_test: bool = False  # from an end-of-unit test: one instruction, every line another concept
    last_seen: date | None = None  # by this learner


def pick_lines(decision: Decision, lines: Sequence[Line], today: date) -> list[Line]:
    """Up to five lines for the decision. Fewer when there are not enough."""
    reached = [line for line in lines if line.lesson <= decision.lesson]
    free = [line for line in reached if is_free(line, today)]

    if decision.kind == "recap":
        picked = []
        not_today = [line for line in reached if line.last_seen != today]
        for concept_id in decision.concept_ids:
            if not any(concept_id in line.concept_ids for line in picked):
                picked += one_line(concept_id, not_today, picked)
    else:
        picked = lines_about(decision.concept_ids[0], free)

    for concept_id in decision.fill_with * LINES:  # round and round
        if len(picked) >= LINES:
            break
        picked += one_line(concept_id, free, picked)
    return picked[:LINES]


def first_lessons(lines: Sequence[Line], today: date) -> dict[str, int]:
    """For the teacher: the earliest lesson with a free line, for every concept that has one."""
    lessons: dict[str, int] = {}
    for line in lines:
        if is_free(line, today):
            for concept_id in line.concept_ids:
                lessons[concept_id] = min(line.lesson, lessons.get(concept_id, line.lesson))
    return lessons


def is_free(line: Line, today: date) -> bool:
    return line.last_seen is None or today >= line.last_seen + COMES_BACK


def lines_about(concept_id: str, free: Sequence[Line]) -> list[Line]:
    """From as few exercises as possible, the one with the most new lines first. Tests are kept for recaps."""
    exercises = defaultdict(list)
    for line in free:
        if concept_id in line.concept_ids:
            exercises[line.exercise_id].append(line)

    def best_first(exercise: list[Line]):
        new = sum(line.last_seen is None for line in exercise)
        return exercise[0].in_test, -min(new, LINES), -min(len(exercise), LINES), exercise[0].position

    picked = []
    for exercise in sorted(exercises.values(), key=best_first):
        chosen = sorted(exercise, key=lambda line: (seen_on(line), line.position))[:LINES - len(picked)]
        picked += sorted(chosen, key=lambda line: line.position)
    return picked


def one_line(concept_id: str, lines: Sequence[Line], picked: list[Line]) -> list[Line]:
    """The line they saw longest ago, or never. From a test if there is a choice."""
    options = [line for line in lines if concept_id in line.concept_ids and line not in picked]
    return [min(options, key=lambda line: (seen_on(line), not line.in_test, line.position))] if options else []


def seen_on(line: Line) -> date:
    return line.last_seen or date.min
