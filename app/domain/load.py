"""Loads an enhanced textbook JSON into the domain tables.

Safe to run again after editing the file: rows are updated, and whatever was removed from the file
gets active = false, because learner answers refer to it.

    python -m app.domain.load /textbooks/diverso1-enhanced.json
"""

import asyncio
import hashlib
import json
import sys
from pathlib import Path

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Base, engine, new_session
from app.domain.tables import Book, Concept, Exercise, Item, ItemTarget, ItemWord, Lesson, Word


async def load_textbook(session: AsyncSession, textbook: dict, file_hash: str) -> dict[str, int]:
    """Write one book and return how many rows each table got. The caller commits."""
    book_id = Path(textbook["based_on"]).stem  # diverso1
    rows = read_rows(textbook, book_id)
    book = {"id": book_id, "title": textbook["book"]["title"], "publisher": textbook["book"]["publisher"],
            "file_hash": file_hash, "loaded_at": func.now()}

    lessons = select(Lesson.id).where(Lesson.book_id == book_id)
    exercises = select(Exercise.id).where(Exercise.lesson_id.in_(lessons))
    items = select(Item.id).where(Item.exercise_id.in_(exercises))
    for table, in_this_book in ((Item, Item.exercise_id.in_(exercises)), (Exercise, Exercise.lesson_id.in_(lessons)),
                                (Concept, Concept.lesson_id.in_(lessons)), (Word, Word.lesson_id.in_(lessons))):
        await session.execute(update(table).where(in_this_book).values(active=False),
                              execution_options={"synchronize_session": False})
    for table in (ItemTarget, ItemWord):  # nothing refers to these, so they are made new
        await session.execute(delete(table).where(table.item_id.in_(items)),
                              execution_options={"synchronize_session": False})

    await session.execute(upsert(Book, book).values(book))
    for table, table_rows in rows.items():
        if table_rows:
            await session.execute(upsert(table, table_rows[0]), table_rows)
    return {table.__tablename__: len(table_rows) for table, table_rows in rows.items()}


def read_rows(textbook: dict, book_id: str) -> dict[type[Base], list[dict]]:
    """Turn the nested file into rows per table, parents first.

    Exercise and item ids are page numbers, so they get the book's name in front: p147-3 -> diverso1-p147-3.
    """
    rows: dict[type[Base], list[dict]] = {Lesson: [], Concept: [], Word: [], Exercise: [], Item: [], ItemTarget: [],
                                          ItemWord: []}
    seen_words: set[str] = set()
    for unit in textbook["units"]:
        for number, lesson in enumerate(unit["lessons"], start=1):
            lesson_id = f"{book_id}-{unit['number']}.{number}"
            rows[Lesson].append({
                "id": lesson_id, "book_id": book_id, "position": len(rows[Lesson]), "unit_number": unit["number"],
                "unit_title": unit["title"], "unit_title_en": unit["title_en"],
                "title": lesson["title"], "title_en": lesson["title_en"],
            })
            for concept in lesson.get("concepts", []):
                rows[Concept].append({
                    "lesson_id": lesson_id, "position": len(rows[Concept]), "active": True,
                    **{key: concept[key] for key in ("id", "title", "title_en", "kind", "tracked", "explanation",
                                                     "explanation_en", "pages", "rules")},
                })
            listed = lesson.get("vocabulary", []) + lesson.get("concepts", [])
            for word in (word for group in listed for word in group.get("words", [])):
                if word["id"] not in seen_words:  # listed in several places, but it belongs to the first
                    seen_words.add(word["id"])
                    rows[Word].append({"id": word["id"], "lesson_id": lesson_id, "position": len(rows[Word]),
                                       "es": word["es"], "en": word["en"], "active": True})
            for exercise in lesson.get("exercises", []):
                exercise_id = f"{book_id}-{exercise['id']}"
                rows[Exercise].append({
                    "id": exercise_id, "lesson_id": lesson_id, "position": len(rows[Exercise]), "active": True,
                    **{key: exercise[key] for key in ("page", "number", "type", "instruction", "instruction_en")},
                    **{key: exercise.get(key) for key in ("example", "example_en", "word_bank")},
                })
                for item in exercise["items"]:
                    item_id = f"{book_id}-{item['id']}"
                    rows[Item].append({
                        "id": item_id, "exercise_id": exercise_id, "position": len(rows[Item]), "active": True,
                        **{key: item[key] for key in ("text", "text_en", "answers")},
                        "options": item.get("options"),
                    })
                    rows[ItemWord] += [{"item_id": item_id, "word_id": word_id} for word_id in item["words"]]
                    for gap, concept_ids in enumerate(item["targets"]):
                        for position, concept_id in enumerate(concept_ids):
                            rows[ItemTarget].append(
                                {"item_id": item_id, "gap": gap, "position": position, "concept_id": concept_id})
    return rows


def upsert(table: type[Base], columns: dict):
    """Insert, or update every given column when the row already exists."""
    key = [column.name for column in table.__table__.primary_key]
    statement = insert(table.__table__)
    changes = {name: statement.excluded[name] for name in columns if name not in key}
    if not changes:
        return statement
    return statement.on_conflict_do_update(index_elements=key, set_=changes)


async def main(path: Path) -> None:
    content = path.read_bytes().replace(b"\r\n", b"\n")  # the same version has the same hash on Windows and Linux
    async with new_session.begin() as session:  # all or nothing
        counts = await load_textbook(session, json.loads(content), hashlib.sha256(content).hexdigest())
    await engine.dispose()
    print(f"Loaded {path.name}: " + ", ".join(f"{count} {table}" for table, count in counts.items()))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m app.domain.load <enhanced textbook JSON>")
    asyncio.run(main(Path(sys.argv[1])))
