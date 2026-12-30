"""A made-up domain model and the steps that many tests start with.

Never put textbook content in the tests: this repo is public.
"""

import asyncio
import json

import httpx2
from sqlalchemy import select

from app.domain.load import load_domain
from app.domain.tables import Version

ADMIN_KEY = "only-for-tests-" + "x" * 32
ADMIN = {"X-Admin-Key": ADMIN_KEY}


LEVEL = {"level": "A1", "level_basis": {"by": "ours"}}


def model(*sections: dict) -> dict:
    return {"level": "A1", "sources": [{"id": "libro", "title": "Libro"}], "sections": list(sections),
            "instructions": [{"id": "completar", "text": "Completa.", "text_en": "Complete."}]}


def section(id: str, concepts: list, words: list = (), level: str = "A1") -> dict:
    """words that are listed in this section, besides those of its concepts."""
    return {"id": id, "title": "Sección", "title_en": "Section", "level": level, "concepts": concepts,
            "goals": [{"text": "Hablar.", "text_en": "Speak."}],
            "vocabulary": [{"id": f"voc-{id}", "id_en": f"voc-{id}", "topic": "Tema", "topic_en": "Topic", "source": "ours",
                            "words": list(words)}]}


def concept(id: str, *exercises: dict) -> dict:
    """With one rule, named after it: test-a-1."""
    return {"id": id, "id_en": id, "title": "Título", "title_en": "Title", "kind": "grammar", "tracked": True, **LEVEL,
            "needs": [], "explanation": "Así.", "explanation_en": "Like this.",
            "rules": [{"id": f"{id}-1", "text": "Regla", "text_en": "Rule", "examples": ["Soy Ana.", "Eres Luis."]}],
            "words": [word(f"{id}-w", "ser", "to be")], "exercises": list(exercises)}


def word(id: str, es: str, en: str) -> dict:
    return {"id": id, "es": es, "en": en, **LEVEL}


def exercise(id: str, items: list, level: str = "A1") -> dict:
    return {"id": id, "type": "fill", "instruction": "completar", "difficulty": 2, "level": level, "items": items}


def item(id: str, text: str, answers: list, targets: list, words: list = (), **more) -> dict:
    """targets: for every gap the concepts it practises. more: options or a hint, for every gap."""
    return {"id": id, "text": text, "text_en": "English", "words": list(words), "source": "ours",
            "gaps": [{"answers": accepted, "rules": [f"{concept_id}-1" for concept_id in concepts], **more}
                     for accepted, concepts in zip(answers, targets)]}


async def create_learner(client, label="P01", email=None) -> dict:
    email = email or f"{label}@example.com"
    response = await client.post("/admin/learners", headers=ADMIN, json={"label": label, "email": email})
    assert response.status_code == 201, response.text
    return response.json()


async def log_in(client, code: str) -> int:
    return (await client.post("/login", json={"code": code})).status_code


async def start(client, session, model: dict, label="P01") -> int:
    """Load the domain model, unless it is there already, and log in as a new learner. Returns their id."""
    if await session.scalar(select(Version.file_hash)) is None:
        await load_domain(session, model, "test.json", "v1")
        await session.commit()
    learner = await create_learner(client, label)
    assert await log_in(client, learner["access_code"]) == 200
    return learner["id"]


class FakeOpenRouter:
    """Gives one reply per request and keeps what was sent. A reply is a text, a whole response, or seconds to wait."""

    def __init__(self) -> None:
        self.replies: list[str | httpx2.Response | float] = []
        self.sent: list[dict] = []
        self.raw = ""

    async def answer(self, request: httpx2.Request) -> httpx2.Response:
        self.sent.append(json.loads(request.content))
        self.raw += request.content.decode() + str(request.headers)
        reply = self.replies.pop(0)
        if isinstance(reply, float):
            await asyncio.sleep(reply)
        if isinstance(reply, httpx2.Response):
            return reply
        return httpx2.Response(200, json={
            "id": "gen-1", "object": "chat.completion", "created": 1, "model": "maker/big", "provider": "Some Company",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": reply}}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 7, "total_tokens": 27, "cost": 0.00012}})
