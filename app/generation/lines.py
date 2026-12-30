"""What every generator gets, and what it gives back: lines that can be shown and checked without looking anything up."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.tables import Concept, Exercise, Item, ItemTarget, ItemWord

LINES = 5  # in one exercise


@dataclass(frozen=True)
class SavedLine:
    """One item of the domain model, with at least one gap for a tracked concept."""

    id: str
    exercise_id: str
    position: int  # in the whole domain model, from easy to hard
    section: int  # the first one in which it can be used, counted from 0
    concept_ids: tuple[str, ...]  # the main concepts of its gaps
    last_seen: date | None = None  # by this learner


@dataclass(frozen=True)
class Situation:
    """What a generator may use besides the decision."""

    learner_id: int
    today: date
    sections: Mapping[str, int]  # for every tracked concept the section that teaches it
    saved: Sequence[SavedLine]  # our own lines
    written: Sequence[str]  # sentences that models wrote for this learner before


class Line(BaseModel):
    """One sentence or question. Saved with the exercise as it was shown, so later changes to the domain model do not matter."""

    item_id: str | None = None  # the line in the domain model; empty when a model wrote it
    type: str
    instruction: str
    instruction_en: str
    example: str | None = None
    example_en: str | None = None
    word_bank: list[str] | None = None
    options: list[str] | None = None
    text: str  # gaps are written as ___
    text_en: str  # gives the answer away: show it only after answering
    answers: list[list[str]]  # for every gap all accepted answers
    concept_ids: list[str | None]  # for every gap the tracked concept its answer counts for
    word_ids: list[str]  # the vocabulary words in it

    @property
    def choices(self) -> list[str]:
        return self.options or self.word_bank or []


@dataclass(frozen=True)
class Made:
    lines: list[Line]
    generator: str  # version of what made them
    llm_call_id: int | None = None


async def from_domain(session: AsyncSession, item_ids: Sequence[str]) -> list[Line]:
    """Our own lines, word for word, in the order of item_ids. A hint is shown after its gap: ___ (to be)"""
    concepts = {(item_id, gap): concept_id for item_id, gap, concept_id in await session.execute(
        select(ItemTarget.item_id, ItemTarget.gap, ItemTarget.concept_id)
        .join(Concept, ItemTarget.concept_id == Concept.id)
        .where(ItemTarget.item_id.in_(item_ids), ItemTarget.position == 0, Concept.tracked)
    )}
    words = defaultdict(list)
    for item_id, word_id in await session.execute(
        select(ItemWord.item_id, ItemWord.word_id).where(ItemWord.item_id.in_(item_ids)).order_by(ItemWord.word_id)
    ):
        words[item_id].append(word_id)
    lines = {item.id: Line(
        item_id=item.id, type=source.type, instruction=source.instruction, instruction_en=source.instruction_en,
        options=item.gaps[0].get("options"), text=with_hints(item), text_en=item.text_en,
        answers=[gap["answers"] for gap in item.gaps], word_ids=words[item.id],
        concept_ids=[concepts.get((item.id, gap)) for gap in range(len(item.gaps))],
    ) for item, source in await session.execute(
        select(Item, Exercise).join(Exercise, Item.exercise_id == Exercise.id).where(Item.id.in_(item_ids)))}
    return [lines[item_id] for item_id in item_ids]


def with_hints(item: Item) -> str:
    first, *others = item.text.split("___")
    return first + "".join(f"___ ({gap['hint']}){text}" if "hint" in gap else f"___{text}"
                           for gap, text in zip(item.gaps, others))
