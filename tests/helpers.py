"""A made-up book and the steps that many tests start with.

Never put textbook content in the tests: this repo is public.
"""

from sqlalchemy import select

from app.domain.load import load_textbook
from app.domain.tables import Book

ADMIN_KEY = "only-for-tests-" + "x" * 32
ADMIN = {"X-Admin-Key": ADMIN_KEY}


def book(*lessons: dict) -> dict:
    return {"based_on": "test.json", "book": {"title": "Libro", "publisher": "Nadie"},
            "units": [{"number": 1, "title": "Uno", "title_en": "One", "lessons": list(lessons)}]}


def lesson(concepts: list, exercises: list, words: list = ()) -> dict:
    """words that are listed in this lesson, besides those of its concepts."""
    return {"title": "Lección", "title_en": "Lesson", "concepts": concepts, "exercises": exercises,
            "vocabulary": [{"id": "voc-test", "words": list(words)}]}


def concept(id: str) -> dict:
    return {"id": id, "title": "Título", "title_en": "Title", "kind": "grammar", "tracked": True,
            "explanation": "Así.", "explanation_en": "Like this.", "pages": [1],
            "rules": [{"text": "Regla", "text_en": "Rule"}], "words": [word(f"{id}-w", "ser", "to be")]}


def word(id: str, es: str, en: str) -> dict:
    return {"id": id, "es": es, "en": en}


def exercise(id: str, items: list, **more) -> dict:
    return {"id": id, "page": 1, "number": "1", "type": "gap_fill", "instruction": "Completa.",
            "instruction_en": "Complete.", "items": items, **more}


def item(id: str, text: str, answers: list, targets: list, words: list = ()) -> dict:
    return {"id": id, "text": text, "text_en": "English", "answers": answers, "targets": targets, "words": list(words)}


async def create_learner(client, label="P01", email=None) -> dict:
    email = email or f"{label}@example.com"
    response = await client.post("/admin/learners", headers=ADMIN, json={"label": label, "email": email})
    assert response.status_code == 201, response.text
    return response.json()


async def log_in(client, code: str) -> int:
    return (await client.post("/login", json={"code": code})).status_code


async def start(client, session, textbook: dict, label="P01") -> int:
    """Load the book, unless it is there already, and log in as a new learner. Returns their id."""
    if await session.scalar(select(Book.id)) is None:
        await load_textbook(session, textbook, "v1")
        await session.commit()
    learner = await create_learner(client, label)
    assert await log_in(client, learner["access_code"]) == 200
    return learner["id"]
