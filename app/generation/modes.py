"""The ways to make an exercise. The admin picks one in the settings, and it counts from the next exercise on.

A mode is a generator. To add one, write a class with these two methods, or combine the blocks of llm_lines.py in
another way, and give it a name here and in Mode.
"""

from collections.abc import Mapping
from typing import Literal, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.generation.lines import Made, Situation
from app.generation.llm_lines import LlmLines, examples, explanation
from app.generation.saved_lines import SavedLines
from app.pedagogy.teacher import Decision

Mode = Literal["domain", "llm", "llm_examples"]


class Generator(Protocol):
    def first_sections(self, situation: Situation) -> Mapping[str, int]:
        """For the teacher: from which section on it can make an exercise about a concept. Left out: not at all."""

    async def make(self, session: AsyncSession, decision: Decision, situation: Situation) -> Made | None:
        """The exercise, or None when it does not work out."""


MODES: dict[Mode, Generator] = {
    "domain": SavedLines(),  # our own lines, word for word
    "llm": LlmLines("llm-1"),  # a model that only gets the topic
    "llm_examples": LlmLines("llm_examples-2", explanation, examples),  # it also gets our explanation and lines to imitate
}
FALLBACK: Mode = "domain"  # when a model does not deliver
