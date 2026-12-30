"""Makes an exercise out of the lines of the domain model, word for word.

The teacher says which concept, this picks the lines. There is no chance involved: the same input always gives the same
exercise.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.generation.lines import LINES, Made, SavedLine, Situation, from_domain
from app.pedagogy.teacher import Decision

VERSION = "saved-2"  # saved with every exercise; change it when the same input would give another one

COMES_BACK = timedelta(days=14)  # until then a line is not used again, except in a recap


class SavedLines:
    def first_sections(self, situation: Situation) -> Mapping[str, int]:
        return first_sections(situation.saved, situation.today)

    async def make(self, session: AsyncSession, decision: Decision, situation: Situation) -> Made | None:
        picked = pick_lines(decision, situation.saved, situation.today)
        return Made(await from_domain(session, [line.id for line in picked]), VERSION) if picked else None


def pick_lines(decision: Decision, lines: Sequence[SavedLine], today: date) -> list[SavedLine]:
    """Up to five lines for the decision. Fewer when there are not enough."""
    reached = [line for line in lines if line.section <= decision.section]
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


def first_sections(lines: Sequence[SavedLine], today: date) -> dict[str, int]:
    """For the teacher: the earliest section with a free line, for every concept that has one."""
    sections: dict[str, int] = {}
    for line in lines:
        if is_free(line, today):
            for concept_id in line.concept_ids:
                sections[concept_id] = min(line.section, sections.get(concept_id, line.section))
    return sections


def is_free(line: SavedLine, today: date) -> bool:
    return line.last_seen is None or today >= line.last_seen + COMES_BACK


def lines_about(concept_id: str, free: Sequence[SavedLine]) -> list[SavedLine]:
    """From as few exercises as possible, the one with the most new lines first."""
    exercises = defaultdict(list)
    for line in free:
        if concept_id in line.concept_ids:
            exercises[line.exercise_id].append(line)

    def best_first(exercise: list[SavedLine]):
        new = sum(line.last_seen is None for line in exercise)
        return -min(new, LINES), -min(len(exercise), LINES), exercise[0].position

    picked = []
    for exercise in sorted(exercises.values(), key=best_first):
        chosen = sorted(exercise, key=lambda line: (seen_on(line), line.position))[:LINES - len(picked)]
        picked += sorted(chosen, key=lambda line: line.position)
    return picked


def one_line(concept_id: str, lines: Sequence[SavedLine], picked: list[SavedLine]) -> list[SavedLine]:
    """The line they saw longest ago, or never."""
    options = [line for line in lines if concept_id in line.concept_ids and line not in picked]
    return [min(options, key=lambda line: (seen_on(line), line.position))] if options else []


def seen_on(line: SavedLine) -> date:
    return line.last_seen or date.min
