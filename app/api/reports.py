"""Problems that learners report, and the list of them for the admin."""

from datetime import datetime
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StringConstraints
from sqlalchemy import select

from app.access.callers import CurrentLearner, require_admin
from app.database import Session
from app.learner.tables import Attempt, Explanation, PracticeExercise, PracticeLine, Report
from app.llm.tables import LlmCall

log = structlog.get_logger()
router = APIRouter(tags=["reports"])


class Problem(BaseModel):
    """unclear = I don't know what to write, unfair = my answer is right too, mistake = something in the line is wrong,
    explanation = the explanation is wrong or does not help."""

    kind: Literal["unclear", "unfair", "mistake", "explanation", "other"]
    comment: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


class ReportRow(BaseModel):
    """Everything that is needed to judge it, without looking anything up."""

    id: int
    created_at: datetime
    learner_id: int
    kind: str
    comment: str | None
    done: bool
    exercise_id: int
    line: int  # counted from 0
    item_id: str | None  # the line in the domain model; empty when a model wrote it
    generator: str
    model: str | None  # the one that wrote the line
    concept_ids: list[str | None]
    instruction: str
    text: str
    choices: list[str]
    accepted: list[list[str]]
    typed: list[str] | None  # empty when they reported it before answering
    verdicts: list[str] | None
    explanation: str | None  # the last one they read


class ReportChange(BaseModel):
    done: bool


@router.post("/exercises/{exercise_id}/lines/{line}/reports", status_code=204)
async def report_problem(exercise_id: int, line: int, problem: Problem, learner: CurrentLearner, session: Session) -> None:
    """Report a problem with a line, before or after answering it. Lines are counted from 0. It does not change the result."""
    theirs = await session.scalar(
        select(PracticeLine.position).join(PracticeExercise)
        .where(PracticeExercise.learner_id == learner.id, PracticeLine.exercise_id == exercise_id, PracticeLine.position == line))
    if theirs is None:
        raise HTTPException(404, "You have no such line")
    session.add(Report(learner_id=learner.id, exercise_id=exercise_id, position=line, kind=problem.kind,
                       comment=problem.comment or None))
    await session.commit()
    log.info("problem_reported", exercise=exercise_id, line=line, kind=problem.kind)


@router.get("/admin/reports", dependencies=[Depends(require_admin)])
async def list_reports(session: Session, done: bool = False) -> list[ReportRow]:
    """The problems that still have to be looked at, the oldest first. With done=true those you have dealt with."""
    explanation = (select(Explanation.text).where(Explanation.attempt_id == Attempt.id)
                   .order_by(Explanation.id.desc()).limit(1).correlate(Attempt).scalar_subquery())
    rows = await session.execute(
        select(Report, PracticeLine.content, PracticeExercise.generator, LlmCall.answered_by, Attempt, explanation)
        .join(PracticeLine, (PracticeLine.exercise_id == Report.exercise_id) & (PracticeLine.position == Report.position))
        .join(PracticeExercise, PracticeExercise.id == Report.exercise_id)
        .outerjoin(LlmCall, LlmCall.id == PracticeExercise.llm_call_id)
        .outerjoin(Attempt, (Attempt.exercise_id == Report.exercise_id) & (Attempt.position == Report.position))
        .where(Report.done == done).order_by(Report.id)
    )
    return [ReportRow(
        id=report.id, created_at=report.created_at, learner_id=report.learner_id, kind=report.kind, comment=report.comment,
        done=report.done, exercise_id=report.exercise_id, line=report.position, item_id=line["item_id"], generator=generator,
        model=model, concept_ids=line["concept_ids"], instruction=line["instruction"], text=line["text"],
        choices=line["options"] or line["word_bank"] or [], accepted=line["answers"],
        typed=attempt.answers if attempt else None,
        verdicts=[result["verdict"] for result in attempt.results] if attempt else None, explanation=text,
    ) for report, line, generator, model, attempt, text in rows]


@router.patch("/admin/reports/{report_id}", status_code=204, dependencies=[Depends(require_admin)])
async def change_report(report_id: int, change: ReportChange, session: Session) -> None:
    """Mark a report as done, or not done after all."""
    report = await session.get(Report, report_id)
    if report is None:
        raise HTTPException(404, "No report with this id")
    report.done = change.done
    await session.commit()
