"""What is taught. Filled from the JSON file of the domain model, read-only while the app runs.

`position` is the order in the file, which is the order to teach. Concepts and words that are removed from the file get
active = false instead of being deleted, because what learners did refers to them. All the rest is made new by every load.

Levels, sources (found_in, level_basis) and the lists inside a concept look the same as in the file. They are described
in schemas/domain.schema.json of the its_app repo.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, false, func, true
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

SCHEMA = {"schema": "domain"}


class Version(Base):
    """Every file that was ever loaded. The newest is the one in use."""

    __tablename__ = "versions"
    __table_args__ = SCHEMA

    file_hash: Mapped[str] = mapped_column(primary_key=True)
    file: Mapped[str]  # spanish-a1-v3.json
    level: Mapped[str]
    sources: Mapped[list[Any]]  # what found_in and source refer to
    loaded_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Section(Base):
    """A topic such as "la casa", with the concepts and words for it. Learners go through them in this order."""

    __tablename__ = "sections"
    __table_args__ = SCHEMA

    id: Mapped[str] = mapped_column(primary_key=True)  # la-casa
    position: Mapped[int]
    title: Mapped[str]
    title_en: Mapped[str]
    level: Mapped[str]  # A1 or A2
    goals: Mapped[list[Any]]  # what you can do afterwards


class Concept(Base):
    __tablename__ = "concepts"
    __table_args__ = SCHEMA

    id: Mapped[str] = mapped_column(primary_key=True)  # ser-estar
    id_en: Mapped[str]
    section_id: Mapped[str] = mapped_column(ForeignKey(Section.id))
    position: Mapped[int]
    title: Mapped[str]
    title_en: Mapped[str]
    kind: Mapped[str]
    tracked: Mapped[bool]  # true = has a mastery estimate (BKT)
    level: Mapped[str]
    level_basis: Mapped[dict[str, Any]]  # why this level
    needs: Mapped[list[Any]]  # ids of the concepts to know first
    explanation: Mapped[str]
    explanation_en: Mapped[str]
    rules: Mapped[list[Any]]
    errors: Mapped[list[Any] | None]  # typical mistakes
    word_ids: Mapped[list[Any]]  # the words it is about
    found_in: Mapped[list[Any] | None]
    active: Mapped[bool] = mapped_column(server_default=true())


class Exercise(Base):
    __tablename__ = "exercises"
    __table_args__ = SCHEMA

    id: Mapped[str] = mapped_column(primary_key=True)  # ser-estar-e1
    concept_id: Mapped[str] = mapped_column(ForeignKey(Concept.id))
    position: Mapped[int]
    type: Mapped[str]  # choose, fill or write
    instruction: Mapped[str]
    instruction_en: Mapped[str]
    difficulty: Mapped[int]  # 1 to 3
    level: Mapped[str]  # can be higher than that of the concept


class Item(Base):
    """One line of an exercise: a sentence or question with one or more gaps, counted from 0."""

    __tablename__ = "items"
    __table_args__ = SCHEMA

    id: Mapped[str] = mapped_column(primary_key=True)  # ser-estar-e1-1
    exercise_id: Mapped[str] = mapped_column(ForeignKey(Exercise.id), index=True)
    position: Mapped[int]
    text: Mapped[str]
    text_en: Mapped[str]  # gives the answer away: show it only after answering
    gaps: Mapped[list[Any]]  # for every gap its answers and rules, and options or a hint
    source: Mapped[str]
    page: Mapped[int | None]


class ItemTarget(Base):
    """A concept that a gap practises: the ones of its rules. Position 0 is the main one, which the answer counts for."""

    __tablename__ = "item_targets"
    __table_args__ = SCHEMA

    item_id: Mapped[str] = mapped_column(ForeignKey(Item.id), primary_key=True)
    gap: Mapped[int] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    concept_id: Mapped[str] = mapped_column(ForeignKey(Concept.id), index=True)


class Word(Base):
    """One vocabulary word. It is the same word, with the same id, wherever the file lists it."""

    __tablename__ = "words"
    __table_args__ = SCHEMA

    id: Mapped[str] = mapped_column(primary_key=True)  # mesa
    section_id: Mapped[str] = mapped_column(ForeignKey(Section.id))  # the first one that lists it
    position: Mapped[int]
    es: Mapped[str]  # la mesa, alemán/-ana
    en: Mapped[str]
    phrase: Mapped[bool] = mapped_column(server_default=false())  # more than one word: por favor, ir al cine
    level: Mapped[str]
    level_basis: Mapped[dict[str, Any]]
    source: Mapped[str | None]  # ours, when no source has it
    found_in: Mapped[list[Any] | None]
    active: Mapped[bool] = mapped_column(server_default=true())


class ItemWord(Base):
    """A word that is in an item, in any form: ir for voy."""

    __tablename__ = "item_words"
    __table_args__ = SCHEMA

    item_id: Mapped[str] = mapped_column(ForeignKey(Item.id), primary_key=True)
    word_id: Mapped[str] = mapped_column(ForeignKey(Word.id), primary_key=True, index=True)


class WordGroup(Base):
    """Words that belong together, such as the rooms of a house. A word can be in several."""

    __tablename__ = "word_groups"
    __table_args__ = SCHEMA

    id: Mapped[str] = mapped_column(primary_key=True)
    id_en: Mapped[str]
    section_id: Mapped[str] = mapped_column(ForeignKey(Section.id))
    position: Mapped[int]
    topic: Mapped[str]
    topic_en: Mapped[str]
    word_ids: Mapped[list[Any]]
    source: Mapped[str]
    page: Mapped[int | None]
    lesson: Mapped[str | None]  # of the source
