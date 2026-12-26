from datetime import UTC, datetime
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from app.domain.tables import Book, Exercise, Item, Lesson
from app.learner.tables import Attempt, Learner, PracticeExercise


def test_migrations_match_the_table_classes():
    """Fails when a table class was changed without a new migration."""
    command.check(Config("alembic.ini"))


def test_an_answered_item_cannot_be_deleted(run_in_database):
    async def check(session) -> None:
        learner = Learner(label="Test", email="test@example.com", access_code_hash="test",
                          access_expires_at=datetime.now(UTC))
        rows = [
            Book(id="test", title="Test", publisher="Test", file_hash="1"),
            Lesson(id="test-1.1", book_id="test", position=0, unit_number=1, unit_title="Uno",
                   unit_title_en="One", title="Lección", title_en="Lesson"),
            Exercise(id="test-p1-1", lesson_id="test-1.1", position=0, page=1, number="1", type="gap_fill",
                     instruction="Completa.", instruction_en="Complete."),
            Item(id="test-p1-1-1", exercise_id="test-p1-1", position=0, text="Yo ___ Ana.",
                 text_en="I am Ana.", answers=[["soy"]]),
            learner,
        ]
        for row in rows:
            session.add(row)
            await session.flush()
        practice = PracticeExercise(learner_id=learner.id, kind="new", concept_ids=[], lesson=0, reason="", teacher="",
                                    generator="")
        session.add(practice)
        await session.flush()
        session.add(Attempt(id=uuid4(), exercise_id=practice.id, learner_id=learner.id, item_id="test-p1-1-1", answers=["soy"],
                            results=[{"correct": True}], domain_version="1"))
        await session.flush()

        with pytest.raises(IntegrityError):
            await session.execute(delete(Item).where(Item.id == "test-p1-1-1"))

    run_in_database(check)
