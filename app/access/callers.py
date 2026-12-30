"""Works out who is calling: the admin (key in a header) or a learner (login cookie).

Endpoints get the learner from here and never from the request itself, so nobody can act as someone else.
"""

import secrets
from datetime import UTC, datetime
from typing import Annotated

import structlog
from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyCookie, APIKeyHeader
from sqlalchemy import select

from app.access.codes import hash_token
from app.config import settings
from app.database import EVERYONE, LOGIN, Session, act_as
from app.learner.tables import Learner, LoginSession

COOKIE = "its_session"

log = structlog.get_logger()

admin_header = APIKeyHeader(name="X-Admin-Key", scheme_name="Admin key", auto_error=False)
login_cookie = APIKeyCookie(name=COOKIE, scheme_name="Login cookie", auto_error=False,
                            description="Set by POST /login, nothing to fill in here.")


async def require_admin(key: Annotated[str | None, Security(admin_header)], session: Session) -> None:
    expected = settings.admin_key
    if expected is None or key is None or not secrets.compare_digest(key.encode(), expected.get_secret_value().encode()):
        log.warning("admin_refused")
        raise HTTPException(401, "Admin key missing or wrong")
    await act_as(session, EVERYONE)


async def get_current_learner(token: Annotated[str | None, Security(login_cookie)], session: Session) -> Learner:
    now = datetime.now(UTC)
    if token:
        await act_as(session, LOGIN)
    learner = token and await session.scalar(
        select(Learner)
        .join(LoginSession)
        .where(LoginSession.token_hash == hash_token(token), LoginSession.expires_at > now,
               Learner.active, Learner.access_expires_at > now)
    )
    if not learner:
        raise HTTPException(401, "Not logged in")
    structlog.contextvars.bind_contextvars(learner=learner.id)
    await act_as(session, str(learner.id))  # from here on the database gives nothing of anybody else
    learner.last_active_at = now
    await session.commit()
    return learner


CurrentLearner = Annotated[Learner, Depends(get_current_learner)]
