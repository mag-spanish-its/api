"""What each learner did and knows. Every table except learners has a learner_id.

attempts and evidence are only added to, never changed. mastery can be recalculated from them. The one exception is
loading a checkpoint, which replaces everything of one learner.
"""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, ForeignKeyConstraint, Identity, Index, UniqueConstraint, false, func, text, true
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.domain.tables import Concept, Word

SCHEMA = {"schema": "app"}


def same_learner(table: str, column: str, target: type[Base]) -> ForeignKeyConstraint:
    """The database refuses a row that belongs to another learner than what it refers to."""
    return ForeignKeyConstraint([column, "learner_id"], [target.id, target.learner_id], name=f"fk_{table}_same_learner")


class Learner(Base):
    __tablename__ = "learners"
    __table_args__ = SCHEMA

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    label: Mapped[str]  # P01, not a real name
    email: Mapped[str] = mapped_column(unique=True)  # the only personal data; nothing else may copy it
    access_code_hash: Mapped[str] = mapped_column(unique=True)
    access_expires_at: Mapped[datetime]  # afterwards neither the code nor a login works
    active: Mapped[bool] = mapped_column(server_default=true())
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_active_at: Mapped[datetime | None]


class LoginSession(Base):
    """One login in one browser. The cookie holds the token, this table only its hash."""

    __tablename__ = "login_sessions"
    __table_args__ = SCHEMA

    token_hash: Mapped[str] = mapped_column(primary_key=True)
    learner_id: Mapped[int] = mapped_column(ForeignKey(Learner.id), index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]


class PracticeExercise(Base):
    """An exercise a learner got: what the teacher decided and why. Not to be confused with those of the domain model."""

    __tablename__ = "practice_exercises"
    __table_args__ = (
        # At most one open exercise per learner.
        Index("uq_practice_exercises_open", "learner_id", unique=True, postgresql_where=text("finished_at IS NULL")),
        Index(None, "learner_id", "id"),
        UniqueConstraint("id", "learner_id"),  # for same_learner
        SCHEMA,
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    learner_id: Mapped[int] = mapped_column(ForeignKey(Learner.id))
    kind: Mapped[str]  # new, practise or recap
    concept_ids: Mapped[list[Any]]  # what it is about; lines that fill it up can be about others
    section: Mapped[int]  # how far they were, counted from 0
    reason: Mapped[str]
    teacher: Mapped[str]  # the version that decided
    mode: Mapped[str]  # the setting at that moment
    generator: Mapped[str]  # the version that made it: saved lines when a model did not deliver
    llm_call_id: Mapped[int | None] = mapped_column(ForeignKey("app.llm_calls.id"))
    domain_version: Mapped[str]  # books.file_hash at that moment
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]


class PracticeLine(Base):
    """One of its lines, in the order shown."""

    __tablename__ = "practice_lines"
    __table_args__ = SCHEMA

    exercise_id: Mapped[int] = mapped_column(ForeignKey(PracticeExercise.id), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[str | None]  # its id in the domain model then, also when it is gone now; empty when a model wrote it
    content: Mapped[dict[str, Any]]  # a Line of app/generation/lines.py, as it was shown


class Attempt(Base):
    """The answers to one line of a practice exercise."""

    __tablename__ = "attempts"
    __table_args__ = (
        ForeignKeyConstraint(["exercise_id", "position"], [PracticeLine.exercise_id, PracticeLine.position]),
        UniqueConstraint("exercise_id", "position"),
        UniqueConstraint("id", "learner_id"),  # for same_learner
        same_learner("attempts", "exercise_id", PracticeExercise),
        SCHEMA,
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    exercise_id: Mapped[int]
    position: Mapped[int]
    learner_id: Mapped[int] = mapped_column(ForeignKey(Learner.id), index=True)
    answers: Mapped[list[Any]]  # one per gap, exactly as typed
    results: Mapped[list[Any]]  # one per gap: what the checker said
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Explanation(Base):
    """What a learner read when they asked why a line was wrong."""

    __tablename__ = "explanations"
    __table_args__ = (same_learner("explanations", "attempt_id", Attempt), SCHEMA)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    attempt_id: Mapped[UUID] = mapped_column(ForeignKey(Attempt.id), index=True)
    learner_id: Mapped[int] = mapped_column(ForeignKey(Learner.id))
    mode: Mapped[str]  # the setting at that moment
    explainer: Mapped[str]  # the version that made it: our explanation when a model did not deliver
    llm_call_id: Mapped[int | None] = mapped_column(ForeignKey("app.llm_calls.id"))
    text: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Report(Base):
    """A problem with a line that a learner reported. Shows what to improve in the domain model and the prompts."""

    __tablename__ = "reports"
    __table_args__ = (
        ForeignKeyConstraint(["exercise_id", "position"], [PracticeLine.exercise_id, PracticeLine.position]),
        same_learner("reports", "exercise_id", PracticeExercise),
        SCHEMA,
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    learner_id: Mapped[int] = mapped_column(ForeignKey(Learner.id))
    exercise_id: Mapped[int]
    position: Mapped[int]
    kind: Mapped[str]
    comment: Mapped[str | None]
    done: Mapped[bool] = mapped_column(server_default=false())  # the admin has dealt with it
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Evidence(Base):
    """One graded gap and how it changed the mastery of its main concept."""

    __tablename__ = "evidence"
    __table_args__ = (UniqueConstraint("attempt_id", "gap"), Index(None, "learner_id", "concept_id"),
                      same_learner("evidence", "attempt_id", Attempt), SCHEMA)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    attempt_id: Mapped[UUID] = mapped_column(ForeignKey(Attempt.id))
    learner_id: Mapped[int] = mapped_column(ForeignKey(Learner.id))
    concept_id: Mapped[str] = mapped_column(ForeignKey(Concept.id))
    gap: Mapped[int]
    correct: Mapped[bool]
    guess: Mapped[float]  # guess chance used in this update
    p_before: Mapped[float]
    p_after: Mapped[float]
    params_version: Mapped[str]  # which BKT parameters were used
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Mastery(Base):
    """What the learner knows now, one row per concept practised."""

    __tablename__ = "mastery"
    __table_args__ = SCHEMA

    learner_id: Mapped[int] = mapped_column(ForeignKey(Learner.id), primary_key=True)
    concept_id: Mapped[str] = mapped_column(ForeignKey(Concept.id), primary_key=True)
    p_known: Mapped[float]
    n_obs: Mapped[int]
    n_correct: Mapped[int]
    n_exercises: Mapped[int]  # with at least one graded gap for it
    mastered_at: Mapped[datetime | None]  # empty again when they lose it, like the next two
    review_step: Mapped[int | None]  # how many reviews went well in a row
    review_due: Mapped[date | None]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class LearnerWord(Base):
    """A vocabulary word the learner has met in an exercise they answered. It does not mean that they know it."""

    __tablename__ = "learner_words"
    __table_args__ = (same_learner("learner_words", "first_exercise_id", PracticeExercise), SCHEMA)

    learner_id: Mapped[int] = mapped_column(ForeignKey(Learner.id), primary_key=True)
    word_id: Mapped[str] = mapped_column(ForeignKey(Word.id), primary_key=True)
    first_exercise_id: Mapped[int] = mapped_column(ForeignKey(PracticeExercise.id))
    first_met_at: Mapped[datetime]
    last_met_at: Mapped[datetime]
    times_met: Mapped[int]  # in how many lines


class Checkpoint(Base):
    """A copy of everything a learner did and knew at one moment, to go back to. See app/learner/checkpoints.py."""

    __tablename__ = "checkpoints"
    __table_args__ = SCHEMA

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    learner_id: Mapped[int] = mapped_column(ForeignKey(Learner.id), index=True)
    name: Mapped[str]
    automatic: Mapped[bool] = mapped_column(server_default=false())  # made before a load, to undo it
    state: Mapped[dict[str, Any]]  # for every table its rows
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
