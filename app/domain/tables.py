"""What is taught. Filled from the enhanced textbook JSON, read-only while the app runs.

`position` is the order in the book. Removed rows get active = false instead of being deleted,
because learner answers refer to them.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, func, true
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

SCHEMA = {"schema": "domain"}


class Book(Base):
    __tablename__ = "books"
    __table_args__ = SCHEMA

    id: Mapped[str] = mapped_column(primary_key=True)  # diverso1
    title: Mapped[str]
    publisher: Mapped[str]
    file_hash: Mapped[str]  # version of the JSON file that was loaded
    loaded_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Lesson(Base):
    __tablename__ = "lessons"
    __table_args__ = SCHEMA

    id: Mapped[str] = mapped_column(primary_key=True)  # diverso1-4.2: unit 4, second lesson
    book_id: Mapped[str] = mapped_column(ForeignKey(Book.id))
    position: Mapped[int]
    unit_number: Mapped[int]
    unit_title: Mapped[str]
    unit_title_en: Mapped[str]
    title: Mapped[str]
    title_en: Mapped[str]


class Concept(Base):
    __tablename__ = "concepts"
    __table_args__ = SCHEMA

    id: Mapped[str] = mapped_column(primary_key=True)  # ser-estar, the same for every book
    lesson_id: Mapped[str] = mapped_column(ForeignKey(Lesson.id))  # where it is first taught
    position: Mapped[int]
    title: Mapped[str]
    title_en: Mapped[str]
    kind: Mapped[str]
    tracked: Mapped[bool]  # true = has a mastery estimate (BKT)
    explanation: Mapped[str]
    explanation_en: Mapped[str]
    pages: Mapped[list[Any]]
    rules: Mapped[list[Any]]  # the book's own text and examples
    active: Mapped[bool] = mapped_column(server_default=true())


class Exercise(Base):
    __tablename__ = "exercises"
    __table_args__ = SCHEMA

    id: Mapped[str] = mapped_column(primary_key=True)  # diverso1-p147-3
    lesson_id: Mapped[str] = mapped_column(ForeignKey(Lesson.id))
    position: Mapped[int]
    page: Mapped[int]
    number: Mapped[str]  # as printed
    type: Mapped[str]
    instruction: Mapped[str]
    instruction_en: Mapped[str]
    example: Mapped[str | None]
    example_en: Mapped[str | None]
    word_bank: Mapped[list[Any] | None]
    active: Mapped[bool] = mapped_column(server_default=true())


class Item(Base):
    """One sentence or question of an exercise. A gap is one answer in it, counted from 0."""

    __tablename__ = "items"
    __table_args__ = SCHEMA

    id: Mapped[str] = mapped_column(primary_key=True)  # diverso1-p147-3-1
    exercise_id: Mapped[str] = mapped_column(ForeignKey(Exercise.id), index=True)
    position: Mapped[int]
    text: Mapped[str]
    text_en: Mapped[str]  # gives the answer away: show it only after answering
    options: Mapped[list[Any] | None]
    answers: Mapped[list[Any]]  # one list of accepted answers per gap
    active: Mapped[bool] = mapped_column(server_default=true())


class ItemTarget(Base):
    """A concept that a gap practises. Position 0 is the main concept, the one the answer counts for."""

    __tablename__ = "item_targets"
    __table_args__ = SCHEMA

    item_id: Mapped[str] = mapped_column(ForeignKey(Item.id), primary_key=True)
    gap: Mapped[int] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    concept_id: Mapped[str] = mapped_column(ForeignKey(Concept.id), index=True)


class Word(Base):
    """One vocabulary word. It is the same word, with the same id, wherever the book lists it."""

    __tablename__ = "words"
    __table_args__ = SCHEMA

    id: Mapped[str] = mapped_column(primary_key=True)  # mesa, the same for every book
    lesson_id: Mapped[str] = mapped_column(ForeignKey(Lesson.id))  # the first lesson that lists it
    position: Mapped[int]
    es: Mapped[str]  # la mesa, alemán/-ana
    en: Mapped[str]
    active: Mapped[bool] = mapped_column(server_default=true())


class ItemWord(Base):
    """A word that is in an item, in any form: ir for voy."""

    __tablename__ = "item_words"
    __table_args__ = SCHEMA

    item_id: Mapped[str] = mapped_column(ForeignKey(Item.id), primary_key=True)
    word_id: Mapped[str] = mapped_column(ForeignKey(Word.id), primary_key=True, index=True)
