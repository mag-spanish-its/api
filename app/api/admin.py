"""Only for the holder of the admin key: create learners, manage their access codes and change the settings."""

from datetime import UTC, datetime
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, EmailStr, StringConstraints
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.callers import require_admin
from app.access.codes import ACCESS_LASTS, hash_access_code, new_access_code
from app.database import Session
from app.learner.tables import Learner, LoginSession
from app.tutor.settings import TutorSettings, change_settings, load_settings

log = structlog.get_logger()
router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


class NewLearner(BaseModel):
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]  # P01, not a real name
    email: Annotated[EmailStr, AfterValidator(str.lower)]


class LearnerRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str
    email: str
    active: bool
    access_expires_at: datetime
    created_at: datetime
    last_active_at: datetime | None


class AccessCode(BaseModel):
    access_code: str
    access_expires_at: datetime


class CreatedLearner(LearnerRow, AccessCode):
    pass


class LearnerChange(BaseModel):
    active: bool | None = None
    access_expires_at: AwareDatetime | None = None


@router.post("/learners", status_code=201)
async def create_learner(new: NewLearner, session: Session) -> CreatedLearner:
    """Create a learner and their access code. The code is shown only now, so copy it and send it to them."""
    code = new_access_code()
    learner = Learner(label=new.label, email=new.email, access_code_hash=hash_access_code(code),
                      access_expires_at=datetime.now(UTC) + ACCESS_LASTS)
    session.add(learner)
    try:
        await session.commit()
    except IntegrityError:
        raise HTTPException(409, "Another learner already has this email") from None
    log.info("learner_created", learner=learner.id)
    return CreatedLearner(**LearnerRow.model_validate(learner).model_dump(), access_code=code)


@router.get("/learners")
async def list_learners(session: Session) -> list[LearnerRow]:
    learners = await session.scalars(select(Learner).order_by(Learner.id))
    return [LearnerRow.model_validate(learner) for learner in learners]


@router.post("/learners/{learner_id}/code")
async def replace_code(learner_id: int, session: Session) -> AccessCode:
    """Give a learner a new code, for example when they lost it. The old one stops working and they are logged out.

    The new code lasts a year again."""
    learner = await find_learner(learner_id, session)
    code = new_access_code()
    learner.access_code_hash = hash_access_code(code)
    learner.access_expires_at = datetime.now(UTC) + ACCESS_LASTS
    await end_logins(learner, session)
    await session.commit()
    log.info("access_code_replaced", learner=learner.id)
    return AccessCode(access_code=code, access_expires_at=learner.access_expires_at)


@router.patch("/learners/{learner_id}")
async def change_learner(learner_id: int, change: LearnerChange, session: Session) -> LearnerRow:
    """Switch a learner off or on, or move the end of their access. Leave out what should stay the same.

    Off logs them out and blocks their code. Their data always stays."""
    learner = await find_learner(learner_id, session)
    for name, value in change.model_dump(exclude_none=True).items():
        setattr(learner, name, value)
    if change.active is False:
        await end_logins(learner, session)
    await session.commit()
    log.info("learner_changed", learner=learner.id, active=learner.active,
             access_expires_at=learner.access_expires_at.isoformat())
    return LearnerRow.model_validate(learner)


@router.get("/settings")
async def get_settings(session: Session) -> TutorSettings:
    """The current settings."""
    return await load_settings(session)


@router.patch("/settings")
async def patch_settings(change: TutorSettings, session: Session) -> TutorSettings:
    """Change settings. Leave out what should stay the same. It counts from the next exercise or explanation on.

    exercise_mode: **domain** = our own lines, **llm** = a model that only gets the topic, **llm_examples** = a model
    that also gets our explanation and our lines to imitate.

    explanation_mode: **domain** = our explanation of the topic, **llm** = a model that only sees the line and the answer,
    **llm_domain** = a model that also gets our explanation and rules."""
    settings = await change_settings(session, change)
    await session.commit()
    log.info("settings_changed", **settings.model_dump())
    return settings


async def find_learner(learner_id: int, session: AsyncSession) -> Learner:
    learner = await session.get(Learner, learner_id)
    if learner is None:
        raise HTTPException(404, "No learner with this id")
    return learner


async def end_logins(learner: Learner, session: AsyncSession) -> None:
    await session.execute(delete(LoginSession).where(LoginSession.learner_id == learner.id))
