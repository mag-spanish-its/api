from datetime import date, datetime

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select

from app.access.callers import CurrentLearner
from app.database import Session
from app.domain.tables import Concept, Lesson, Word
from app.learner.tables import LearnerWord, Mastery

router = APIRouter(tags=["learner"])


class Me(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str


class ConceptProgress(BaseModel):
    id: str
    title: str
    title_en: str
    unit: int
    lesson: str
    lesson_en: str
    status: str  # not_started, in_progress or mastered
    mastery: float | None  # from 0 to 1; empty until the first answer
    answered: int  # graded gaps
    right: int
    review_due: date | None  # only while mastered


class Summary(BaseModel):
    concepts: int
    not_started: int
    in_progress: int
    mastered: int
    due: int  # mastered, and due for revision today


class WordCount(BaseModel):
    all: int
    introduced: int  # met in an exercise, not necessarily known


class MetWord(BaseModel):
    id: str
    es: str
    en: str
    times_met: int  # in how many lines
    first_met_at: datetime
    last_met_at: datetime


class Progress(BaseModel):
    summary: Summary
    words: WordCount
    concepts: list[ConceptProgress]


@router.get("/me")
async def get_me(learner: CurrentLearner) -> Me:
    """Who is logged in."""
    return Me.model_validate(learner)


@router.get("/progress")
async def get_progress(learner: CurrentLearner, session: Session) -> Progress:
    """Mastery of every tracked concept, in the order of the book."""
    concepts = [
        describe(concept, lesson, mastery)
        for concept, lesson, mastery in await session.execute(
            select(Concept, Lesson, Mastery).join(Lesson, Concept.lesson_id == Lesson.id)
            .outerjoin(Mastery, (Mastery.concept_id == Concept.id) & (Mastery.learner_id == learner.id))
            .where(Concept.tracked, Concept.active).order_by(Concept.position)
        )
    ]
    all_words, introduced = (await session.execute(
        select(func.count(), func.count(LearnerWord.word_id)).select_from(Word)
        .outerjoin(LearnerWord, (LearnerWord.word_id == Word.id) & (LearnerWord.learner_id == learner.id))
        .where(Word.active)
    )).one()
    today = datetime.now().date()
    statuses = [concept.status for concept in concepts]
    return Progress(
        summary=Summary(
            concepts=len(concepts),
            **{status: statuses.count(status) for status in ("not_started", "in_progress", "mastered")},
            due=sum(concept.review_due is not None and concept.review_due <= today for concept in concepts),
        ),
        words=WordCount(all=all_words, introduced=introduced),
        concepts=concepts,
    )


@router.get("/words")
async def get_words(learner: CurrentLearner, session: Session) -> list[MetWord]:
    """The words this learner has met in exercises, the newest first."""
    rows = await session.execute(
        select(Word, LearnerWord).join(LearnerWord, LearnerWord.word_id == Word.id)
        .where(LearnerWord.learner_id == learner.id).order_by(LearnerWord.first_met_at.desc(), Word.position)
    )
    return [MetWord(id=word.id, es=word.es, en=word.en, times_met=met.times_met, first_met_at=met.first_met_at,
                    last_met_at=met.last_met_at) for word, met in rows]


def describe(concept: Concept, lesson: Lesson, mastery: Mastery | None) -> ConceptProgress:
    status = "not_started" if mastery is None else "mastered" if mastery.mastered_at else "in_progress"
    return ConceptProgress(
        id=concept.id, title=concept.title, title_en=concept.title_en,
        unit=lesson.unit_number, lesson=lesson.title, lesson_en=lesson.title_en, status=status,
        mastery=round(mastery.p_known, 3) if mastery else None, answered=mastery.n_obs if mastery else 0,
        right=mastery.n_correct if mastery else 0, review_due=mastery.review_due if mastery else None,
    )
