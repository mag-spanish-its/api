from datetime import UTC, datetime, timedelta
from typing import Annotated

import structlog
from fastapi import APIRouter, Cookie, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import delete, select

from app.access.callers import COOKIE, CurrentLearner
from app.access.codes import hash_access_code, hash_token, new_token
from app.api.learners import Me
from app.config import settings
from app.database import LOGIN, Session, act_as
from app.learner.tables import Learner, LoginSession

LOGIN_LASTS = timedelta(days=90)

log = structlog.get_logger()
router = APIRouter(tags=["login"])


class Login(BaseModel):
    code: str


@router.post("/login")
async def log_in(login: Login, response: Response, session: Session,
                 old_token: Annotated[str | None, Cookie(alias=COOKIE, include_in_schema=False)] = None) -> Me:
    """Log in with an access code. Sets the cookie that identifies the learner from then on."""
    now = datetime.now(UTC)
    await act_as(session, LOGIN)
    learner = await session.scalar(
        select(Learner).where(Learner.access_code_hash == hash_access_code(login.code), Learner.active)
    )
    if learner is None:
        log.warning("login_refused")
        raise HTTPException(401, "This code is not valid")
    if learner.access_expires_at <= now:
        log.warning("login_refused", learner=learner.id, expired=True)
        raise HTTPException(401, "This code has expired")
    structlog.contextvars.bind_contextvars(learner=learner.id)

    token = new_token()
    await session.execute(
        delete(LoginSession).where(LoginSession.learner_id == learner.id, LoginSession.expires_at <= now)
    )
    if old_token:  # this browser was logged in already, and its cookie is replaced now
        await session.execute(delete(LoginSession).where(LoginSession.token_hash == hash_token(old_token)))
    session.add(LoginSession(token_hash=hash_token(token), learner_id=learner.id, expires_at=now + LOGIN_LASTS))
    await session.commit()
    log.info("logged_in")
    response.set_cookie(COOKIE, token, max_age=int(LOGIN_LASTS.total_seconds()),
                        httponly=True, samesite="lax", secure=settings.cookie_secure)
    return Me.model_validate(learner)


@router.post("/logout", status_code=204)
async def log_out(learner: CurrentLearner, response: Response, session: Session,
                  token: Annotated[str, Cookie(alias=COOKIE, include_in_schema=False)]) -> None:
    """End this login. Logins on other devices stay."""
    await session.execute(delete(LoginSession).where(LoginSession.token_hash == hash_token(token)))
    await session.commit()
    log.info("logged_out")
    response.delete_cookie(COOKIE, httponly=True, samesite="lax", secure=settings.cookie_secure)
