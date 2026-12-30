from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ForeignKey, Identity, Index, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.learner.tables import Learner


class LlmCall(Base):
    """One question to a model, answered or not. Shows how an answer came about and what every learner uses."""

    __tablename__ = "llm_calls"
    __table_args__ = (Index(None, "learner_id", "created_at"), {"schema": "app"})

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    learner_id: Mapped[int | None] = mapped_column(ForeignKey(Learner.id))  # empty: not made for a learner
    task: Mapped[str]  # as in llm.toml
    prompt_version: Mapped[str]
    model: Mapped[str]  # the one we asked
    answered_by: Mapped[str | None]  # the one that answered, for example the fallback
    provider: Mapped[str | None]  # the company that ran it
    messages: Mapped[list[Any]]  # everything sent and received, also an answer that had to be corrected
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]  # thinking included
    cost: Mapped[Decimal | None]  # in dollars; empty when OpenRouter did not say
    seconds: Mapped[float]
    error: Mapped[str | None]  # why there is no answer
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
