from fastapi import APIRouter
from sqlalchemy import text

from app.database import Session

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(session: Session) -> dict[str, str]:
    """Fails when the database cannot be reached."""
    await session.execute(text("select 1"))
    return {"status": "ok"}
