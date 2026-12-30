"""The teacher decides what a learner does next: which concept, and why. It does not pick the lines.

Plain rules, no LLM, so that every decision can be explained. It only reads what it is given and changes nothing.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from app.learner import bkt

VERSION = "teacher-1"  # saved with every decision; change it when a rule or a value changes

IN_PROGRESS = 3  # no new concept while this many are in progress
BETWEEN_RECAPS = 2  # other exercises
RECAP_FROM = 3  # concepts due, so that a recap revises several at once ...
RECAP_LATE = timedelta(days=2)  # ... but none of them waits longer than this
RECAP_CONCEPTS = 5  # one line each
REST_AFTER = 4  # exercises without mastery
REST = timedelta(days=7)

Kind = Literal["new", "practise", "recap"]


@dataclass(frozen=True)
class ConceptState:
    """One tracked concept and how far the learner is with it."""

    id: str
    section: int  # the section that teaches it, counted from 0
    lines_from: int | None  # earliest section with a line for it that they could get now, None = there is none
    gaps: int = 0  # graded gaps, also those from exercises about other concepts
    exercises: int = 0  # exercises that were about this concept
    last_exercise: date | None = None
    p_known: float = bkt.START
    mastered: bool = False
    review_due: date | None = None  # set when mastered


@dataclass(frozen=True)
class Given:
    """An exercise the learner already got."""

    kind: Kind
    concept_id: str | None = None  # None for a recap
    section: int = 0  # the section of that decision


@dataclass(frozen=True)
class Decision:
    kind: Kind
    concept_ids: tuple[str, ...]  # one concept, or several for a recap
    fill_with: tuple[str, ...]  # concepts to use, in this order, when there are not enough lines
    section: int  # use only lines up to this section
    reason: str
    teacher: str = VERSION


def choose(concepts: Sequence[ConceptState], recent: Sequence[Given], today: date) -> Decision | None:
    """concepts in the order to teach them; recent = at least the last two exercises, the latest at the end.

    None = nothing to do today."""
    reached = recent[-1].section if recent else 0  # how far they are; it never goes back
    due = [c for c in mastered(concepts) if c.review_due <= today]

    worth_it = len(due) >= RECAP_FROM or (due and due[0].review_due + RECAP_LATE <= today)
    if worth_it and all(exercise.kind != "recap" for exercise in recent[-BETWEEN_RECAPS:]):
        return recap(due, concepts, reached)

    last = recent[-1].concept_id if recent else None
    for section in range(reached, max(reached, last_section(concepts)) + 1):
        ready = [c for c in concepts if not c.mastered and has_lines(c, section)]
        new = [c for c in ready if not c.exercises and c.section <= section]
        in_progress = [c for c in ready if c.exercises and not is_resting(c, today)]
        if new and len(in_progress) < IN_PROGRESS:
            return about("new", new[0], concepts, section, f"next topic, {len(in_progress)} others in progress")
        if others := [c for c in in_progress if c.id != last]:
            weakest = min(others, key=lambda c: c.p_known)
            return about("practise", weakest, concepts, section,
                         f"lowest mastery in progress ({weakest.p_known:.2f}), not the one they just did")

    # The end of the last section.
    if in_progress:
        return about("practise", in_progress[0], concepts, section,
                     f"the only one left in progress ({in_progress[0].p_known:.2f})")
    return recap(due, concepts, section) if due else None


def recap(due: list[ConceptState], concepts: Sequence[ConceptState], section: int) -> Decision:
    chosen = tuple(c.id for c in due[:RECAP_CONCEPTS])
    fill_with = tuple(c.id for c in [*mastered(concepts), *practised(concepts)] if c.id not in chosen)
    return Decision("recap", chosen, fill_with, section, f"{len(due)} due for revision, the oldest since {due[0].review_due}")


def about(kind: Kind, concept: ConceptState, concepts: Sequence[ConceptState], section: int, why: str) -> Decision:
    fill_with = tuple(c.id for c in [*practised(concepts), *mastered(concepts)] if c.id != concept.id)
    return Decision(kind, (concept.id,), fill_with, section, why)


def mastered(concepts: Sequence[ConceptState]) -> list[ConceptState]:
    """Mastered, the one that is due for revision soonest first."""
    return sorted((c for c in concepts if c.mastered), key=lambda c: c.review_due)


def practised(concepts: Sequence[ConceptState]) -> list[ConceptState]:
    """Practised before but not mastered, the weakest first."""
    return sorted((c for c in concepts if c.gaps and not c.mastered), key=lambda c: c.p_known)


def is_resting(concept: ConceptState, today: date) -> bool:
    """After every few exercises without mastery they get a week off, and come back with fresh eyes."""
    return concept.exercises % REST_AFTER == 0 and today < concept.last_exercise + REST


def has_lines(concept: ConceptState, section: int) -> bool:
    return concept.lines_from is not None and concept.lines_from <= section


def last_section(concepts: Sequence[ConceptState]) -> int:
    return max((max(c.section, c.lines_from or 0) for c in concepts), default=0)
