"""Loads the JSON file of the domain model into the domain tables, instead of what is there.

Safe to run again after editing the file. Concepts and words that were removed from it get active = false, because what
learners did refers to them.

    python -m app.domain.load /textbooks/spanish-a1-v3.json
"""

import asyncio
import hashlib
import json
import sys
from pathlib import Path

from sqlalchemy import delete, func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Base, owner_engine
from app.domain.load_dictionary import link_words
from app.domain.tables import (
    Concept, Exercise, Item, ItemTarget, ItemWord, Section, Version, Word, WordGroup,
)


async def load_domain(session: AsyncSession, model: dict, file: str, file_hash: str) -> dict[str, int]:
    """Write the whole model and return how many rows each table got. The caller commits."""
    rows = read_rows(model)
    for table in (Concept, Word):
        await session.execute(update(table).values(active=False), execution_options={"synchronize_session": False})
    for table in (ItemTarget, ItemWord, Item, Exercise, WordGroup):  # nothing refers to these, so they are made new
        await session.execute(delete(table), execution_options={"synchronize_session": False})

    version = {"file_hash": file_hash, "file": file, "level": model["level"], "sources": model["sources"],
               "loaded_at": func.now()}
    await session.execute(upsert(Version, version).values(version))
    for table, table_rows in rows.items():
        if table_rows:
            await session.execute(upsert(table, table_rows[0]), table_rows)
    await link_words(session)  # to the dictionary
    return {table.__tablename__: len(table_rows) for table, table_rows in rows.items()}


def read_rows(model: dict) -> dict[type[Base], list[dict]]:
    """Turn the nested file into rows per table, parents first."""
    rows: dict[type[Base], list[dict]] = {table: [] for table in (
        Section, Concept, Word, WordGroup, Exercise, Item, ItemTarget, ItemWord)}
    instructions = {instruction["id"]: instruction for instruction in model["instructions"]}
    concept_of = {rule["id"]: concept["id"] for section in model["sections"] for concept in section["concepts"]
                  for rule in concept["rules"]}
    seen_words: set[str] = set()

    def add(table: type[Base], source: dict, **more) -> None:
        """A row with the columns that the file has under the same name, and these."""
        columns = [name for name in table.__table__.columns.keys() if name not in ("position", "active")]
        row = {name: source.get(name) for name in columns} | more
        if "position" in table.__table__.columns:
            row.setdefault("position", len(rows[table]))
        if "active" in table.__table__.columns:
            row["active"] = True
        rows[table].append(row)

    for section in model["sections"]:
        section_id = section["id"]
        add(Section, section)
        groups = section.get("vocabulary", [])
        for word in (word for group in groups + section["concepts"] for word in group.get("words", [])):
            if word["id"] not in seen_words:  # listed in several places, but it belongs to the first
                seen_words.add(word["id"])
                add(Word, word, section_id=section_id, phrase=word.get("phrase", False))
        for group in groups:
            add(WordGroup, group, section_id=section_id, word_ids=[word["id"] for word in group["words"]])

        for concept in section["concepts"]:
            add(Concept, concept, section_id=section_id, word_ids=[word["id"] for word in concept.get("words", [])])
            for exercise in concept.get("exercises", []):
                instruction = instructions[exercise["instruction"]]
                add(Exercise, exercise, concept_id=concept["id"], instruction=instruction["text"],
                    instruction_en=instruction["text_en"])
                for item in exercise["items"]:
                    add(Item, item, exercise_id=exercise["id"])
                    for word_id in item["words"]:
                        add(ItemWord, {}, item_id=item["id"], word_id=word_id)
                    for number, gap in enumerate(item["gaps"]):
                        targets = dict.fromkeys(concept_of[rule_id] for rule_id in gap["rules"])
                        for position, concept_id in enumerate(targets):
                            add(ItemTarget, {}, item_id=item["id"], gap=number, position=position, concept_id=concept_id)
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
    engine = owner_engine()
    async with AsyncSession(engine) as session, session.begin():  # all or nothing
        counts = await load_domain(session, json.loads(content), path.name, hashlib.sha256(content).hexdigest())
    await engine.dispose()
    print(f"Loaded {path.name}: " + ", ".join(f"{count} {table}" for table, count in counts.items()))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m app.domain.load <JSON file of the domain model>")
    asyncio.run(main(Path(sys.argv[1])))
