"""Reads llm.toml: which model does which job."""

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, TypeAdapter

FILE = Path(__file__).parents[2] / "llm.toml"


class ModelSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a typing mistake is an error, not ignored

    model: str
    fallback: str | None = None
    temperature: float | None = None
    thinking: Literal["none", "minimal", "low", "medium", "high"] | None = None
    max_tokens: int = 8000
    seconds: float = 60


def load_models() -> dict[str, ModelSettings]:
    """The settings of every task. Read again for every call, so that changes count at once."""
    return TypeAdapter(dict[str, ModelSettings]).validate_python(tomllib.loads(FILE.read_text("utf-8")))
