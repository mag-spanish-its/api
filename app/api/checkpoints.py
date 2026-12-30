"""For the admin: save what a learner did and knows, go back to it, or start over."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StringConstraints
from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import JSONPATH
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.callers import require_admin
from app.api.admin import find_learner
from app.database import Session
from app.learner import checkpoints
from app.learner.tables import Checkpoint, Report

router = APIRouter(prefix="/admin", tags=["checkpoints"], dependencies=[Depends(require_admin)])


class NewCheckpoint(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class CheckpointRow(BaseModel):
    id: int
    name: str
    automatic: bool  # made before the last load or start over, to undo it
    created_at: datetime
    exercises: int  # how many finished ones are in it
    lost_reports: int  # open reports that are not in it, and would go when it is loaded


class Checkpoints(BaseModel):
    open_reports: int  # would go when starting over
    checkpoints: list[CheckpointRow]


@router.get("/learners/{learner_id}/checkpoints")
async def list_checkpoints(learner_id: int, session: Session) -> Checkpoints:
    """The checkpoints of a learner, the newest first."""
    await find_learner(learner_id, session)
    open_reports = set(await session.scalars(
        select(Report.id).where(Report.learner_id == learner_id, Report.done.is_(False))))
    rows = await session.execute(
        select(Checkpoint.id, Checkpoint.name, Checkpoint.automatic, Checkpoint.created_at,
               func.jsonb_array_length(func.jsonb_path_query_array(
                   Checkpoint.state, cast("$.practice_exercises[*] ? (@.finished_at != null)", JSONPATH))).label("exercises"),
               func.jsonb_path_query_array(Checkpoint.state, cast("$.reports[*].id", JSONPATH)).label("reports"))
        .where(Checkpoint.learner_id == learner_id).order_by(Checkpoint.id.desc()))
    return Checkpoints(open_reports=len(open_reports), checkpoints=[
        CheckpointRow(id=row.id, name=row.name, automatic=row.automatic, created_at=row.created_at,
                      exercises=row.exercises, lost_reports=len(open_reports.difference(row.reports))) for row in rows])


@router.post("/learners/{learner_id}/checkpoints", status_code=201)
async def save_checkpoint(learner_id: int, new: NewCheckpoint, session: Session) -> dict[str, int]:
    """Save everything this learner did and knows now."""
    await find_learner(learner_id, session)
    checkpoint = await checkpoints.save(session, learner_id, new.name)
    await session.commit()
    return {"id": checkpoint.id}


@router.post("/learners/{learner_id}/start-over", status_code=204)
async def start_over(learner_id: int, session: Session) -> None:
    """Remove everything this learner did. What was there stays as an automatic checkpoint."""
    await find_learner(learner_id, session)
    await checkpoints.start_over(session, learner_id)
    await session.commit()


@router.post("/checkpoints/{checkpoint_id}/load", status_code=204)
async def load_checkpoint(checkpoint_id: int, session: Session) -> None:
    """Replace everything the learner did and knows by this checkpoint. What was there stays as an automatic checkpoint."""
    try:
        await checkpoints.load(session, await find_checkpoint(checkpoint_id, session))
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "This checkpoint is older than the tables and cannot be loaded. Nothing was changed") from None


@router.delete("/checkpoints/{checkpoint_id}", status_code=204)
async def delete_checkpoint(checkpoint_id: int, session: Session) -> None:
    await session.delete(await find_checkpoint(checkpoint_id, session))
    await session.commit()


async def find_checkpoint(checkpoint_id: int, session: AsyncSession) -> Checkpoint:
    checkpoint = await session.get(Checkpoint, checkpoint_id)
    if checkpoint is None:
        raise HTTPException(404, "No checkpoint with this id")
    return checkpoint
