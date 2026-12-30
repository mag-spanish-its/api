"""What the admin can change while the app runs. It counts from the next exercise or explanation on."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.explaining.modes import ExplanationMode
from app.generation.modes import Mode


class TutorSettings(BaseModel):
    """To add a setting, add a field with a default. It needs no migration."""

    exercise_mode: Mode = "domain"
    explanation_mode: ExplanationMode = "domain"


class Setting(Base):
    """One changed setting. Those that were never changed have their default and no row."""

    __tablename__ = "settings"
    __table_args__ = {"schema": "app"}

    name: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


async def load_settings(session: AsyncSession) -> TutorSettings:
    return TutorSettings(**{name: value for name, value in await session.execute(select(Setting.name, Setting.value))})


async def change_settings(session: AsyncSession, change: TutorSettings) -> TutorSettings:
    """Saves only the settings that were given."""
    for name, value in change.model_dump(exclude_unset=True).items():
        row = insert(Setting).values(name=name, value=value)
        await session.execute(row.on_conflict_do_update(index_elements=[Setting.name],
                                                        set_={"value": row.excluded.value, "updated_at": func.now()}))
    return await load_settings(session)
