from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.callers import CurrentLearner
from app.database import Session
from app.domain.hover import translate
from app.domain.tables import Concept, Word
from app.generation.lines import Line
from app.learner.tables import Attempt, Evidence, LearnerWord, Mastery, PracticeExercise
from app.tutor import next_exercise
from app.tutor.explain_mistake import NothingToExplain, explain_mistake
from app.tutor.submit_answers import DoesNotFit, NotFound, submit_answers

router = APIRouter(tags=["practice"])


class ConceptOut(BaseModel):
    id: str
    title: str
    title_en: str
    explanation: str | None  # only for a new concept, to read before the exercise
    explanation_en: str | None


class HoverWord(BaseModel):
    """What to show when the learner points at text[start:end]."""

    start: int
    end: int
    en: str
    entry_id: str  # to open it: GET /dictionary/{entry_id}


class LineOut(BaseModel):
    """One sentence or question. Lines can come from different exercises, so each has its own instruction.

    Never add the answers or text_en here: they give the answer away.
    """

    id: str | None  # of the line in the domain model; empty when a model wrote it
    type: str
    instruction: str
    instruction_en: str
    example: str | None
    example_en: str | None
    word_bank: list[str] | None
    options: list[str] | None
    text: str  # gaps are written as ___
    gaps: int  # how many answers to send
    words: list[HoverWord]  # single words of the text that have a translation


class ExerciseOut(BaseModel):
    id: int
    kind: str  # new, practise or recap
    reason: str
    generator: str  # what made it: saved-2, llm-1 or llm_examples-2
    concepts: list[ConceptOut]
    lines: list[LineOut]


@router.get("/exercises/next", responses={204: {"description": "Nothing to do today"},
                                          503: {"description": "Could not make an exercise, try again"}})
async def get_next_exercise(learner: CurrentLearner, session: Session) -> ExerciseOut:
    """The next exercise. You get the same one again until it is finished. When a model writes it, this can take a minute."""
    try:
        exercise = await next_exercise.get_next_exercise(session, learner.id)
    except next_exercise.NoExercise:
        raise HTTPException(503, "No exercise could be made right now, try again") from None
    return await show(session, exercise) if exercise else Response(status_code=204)


class Answers(BaseModel):
    """For every line, in the order shown, one text per gap. An empty text is a wrong answer."""

    answers: list[list[Annotated[str, StringConstraints(max_length=500)]]]


class IssueOut(BaseModel):
    kind: str  # accent, enye (n for ñ) or opening_mark (missing ¿ or ¡)
    typed: str
    expected: str


class GapResult(BaseModel):
    typed: str
    verdict: str  # right, wrong or unsure
    expected: str
    issues: list[IssueOut]  # small mistakes that do not change the verdict


class LineResult(BaseModel):
    id: str | None
    text: str
    text_en: str
    gaps: list[GapResult]
    words: list[HoverWord]


class ConceptResult(BaseModel):
    id: str
    title: str
    title_en: str
    explanation: str
    explanation_en: str
    before: float  # mastery from 0 to 1
    after: float
    mastered: bool  # now


class WordOut(BaseModel):
    id: str
    es: str
    en: str


class ExerciseResult(BaseModel):
    id: int
    lines: list[LineResult]
    concepts: list[ConceptResult]
    new_words: list[WordOut]  # met for the first time


@router.post("/exercises/{exercise_id}/answers")
async def answer_exercise(exercise_id: int, submitted: Answers, learner: CurrentLearner, session: Session) -> ExerciseResult:
    """Submit all answers of an exercise at once and finish it. Sending them again changes nothing."""
    try:
        exercise = await submit_answers(session, learner.id, exercise_id, submitted.answers)
    except NotFound:
        raise HTTPException(404, "You have no exercise with this id") from None
    except DoesNotFit:
        raise HTTPException(422, "Send one list per line, in the order shown, with one text per gap") from None
    return await show_result(session, exercise)


class ExplanationOut(BaseModel):
    text: str  # Spanish words can stand between *asterisks*
    explainer: str  # what made it: topic-1, explain_llm-1 or explain_llm_domain-2


@router.post("/exercises/{exercise_id}/lines/{line}/explanation")
async def explain_line(exercise_id: int, line: int, learner: CurrentLearner, session: Session) -> ExplanationOut:
    """Why the answer to a line was wrong. Lines are counted from 0. Asking again gives the same text.

    When a model writes it, this can take a minute."""
    try:
        explanation = await explain_mistake(session, learner.id, exercise_id, line)
    except NotFound:
        raise HTTPException(404, "You have not answered such a line") from None
    except NothingToExplain:
        raise HTTPException(409, "Your answer to this line was right") from None
    return ExplanationOut(text=explanation.text, explainer=explanation.explainer)


async def show(session: AsyncSession, exercise: PracticeExercise) -> ExerciseOut:
    concepts = {concept.id: concept for concept in await session.scalars(
        select(Concept).where(Concept.id.in_(exercise.concept_ids)))}
    is_new = exercise.kind == "new"
    lines = await next_exercise.lines_of(session, exercise)
    return ExerciseOut(
        id=exercise.id, kind=exercise.kind, reason=exercise.reason, generator=exercise.generator,
        concepts=[ConceptOut(id=c.id, title=c.title, title_en=c.title_en,
                             explanation=c.explanation if is_new else None,
                             explanation_en=c.explanation_en if is_new else None)
                  for c in (concepts[id] for id in exercise.concept_ids)],
        lines=[LineOut(id=line.item_id, gaps=len(line.answers), words=words, **line.model_dump(include=set(LineOut.model_fields)))
               for line, words in zip(lines, await hover_words(session, lines))],
    )


async def hover_words(session: AsyncSession, lines: list[Line]) -> list[list[HoverWord]]:
    return [[HoverWord(**asdict(word)) for word in words] for words in await translate(session, lines)]


async def show_result(session: AsyncSession, exercise: PracticeExercise) -> ExerciseResult:
    """Read back from what was saved, so it is the same every time."""
    lines = await next_exercise.lines_of(session, exercise)
    attempts = await session.scalars(select(Attempt).where(Attempt.exercise_id == exercise.id).order_by(Attempt.position))
    changes: dict[str, ConceptResult] = {}
    for evidence, concept, mastered_at in await session.execute(
        select(Evidence, Concept, Mastery.mastered_at)
        .join(Attempt, Evidence.attempt_id == Attempt.id).join(Concept, Evidence.concept_id == Concept.id)
        .join(Mastery, (Mastery.concept_id == Concept.id) & (Mastery.learner_id == Evidence.learner_id))
        .where(Attempt.exercise_id == exercise.id).order_by(Evidence.id)
    ):
        shown = changes.setdefault(concept.id, ConceptResult(
            id=concept.id, title=concept.title, title_en=concept.title_en, explanation=concept.explanation,
            explanation_en=concept.explanation_en, before=round(evidence.p_before, 3), after=0,
            mastered=mastered_at is not None))
        shown.after = round(evidence.p_after, 3)
    new_words = await session.scalars(
        select(Word).join(LearnerWord, LearnerWord.word_id == Word.id)
        .where(LearnerWord.learner_id == exercise.learner_id, LearnerWord.first_exercise_id == exercise.id)
        .order_by(Word.position)
    )
    return ExerciseResult(
        id=exercise.id,
        lines=[LineResult(id=line.item_id, text=line.text, text_en=line.text_en,
                          gaps=[GapResult(typed=typed, **result) for typed, result in zip(attempt.answers, attempt.results)],
                          words=words)
               for line, attempt, words in zip(lines, attempts, await hover_words(session, lines))],
        concepts=list(changes.values()),
        new_words=[WordOut(id=word.id, es=word.es, en=word.en) for word in new_words],
    )
