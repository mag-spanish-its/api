from copy import deepcopy

from helpers import concept, exercise, item, model, section, word
from sqlalchemy import select

from app.domain.load import load_domain
from app.domain.tables import (
    Concept, Exercise, Item, ItemTarget, ItemWord, Section, Version, Word, WordGroup,
)

MODEL = model(
    section("test-1", [concept("test-ser", exercise("test-ser-e1", [
        item("test-ser-e1-1", "Yo ___ Ana y tú ___ Luis.", [["soy"], ["eres"]], [["test-ser"], []], ["test-ser-w"]),
        item("test-ser-e1-2", "Yo ___ alto.", [["soy"]], [["test-ser"]], options=["soy", "es"])]))]),
    section("test-2", [concept("test-estar", exercise("test-estar-e1", [
        item("test-estar-e1-1", "Yo ___ aquí.", [["estoy"]], [["test-estar", "test-ser"]], ["test-ser-w", "test-w"])]))],
            words=[word("test-w", "aquí", "here"), word("test-ser-w", "ser", "to be")], level="A2"),
)


async def load(session, changed: dict = MODEL, version: str = "v1") -> None:
    await load_domain(session, changed, "test.json", version)


async def ids(session, table, *where) -> list[str]:
    return list(await session.scalars(select(table.id).where(*where).order_by(table.position)))


def test_loads_the_whole_file_in_order(run_in_database):
    async def check(session) -> None:
        await load(session)

        version = await session.get(Version, "v1")
        assert (version.file, version.level, version.sources) == ("test.json", "A1", [{"id": "libro", "title": "Libro"}])
        assert await ids(session, Section) == ["test-1", "test-2"]
        assert await ids(session, Concept) == ["test-ser", "test-estar"]
        assert await ids(session, Exercise) == ["test-ser-e1", "test-estar-e1"]
        assert await ids(session, Item) == ["test-ser-e1-1", "test-ser-e1-2", "test-estar-e1-1"]
        assert await ids(session, WordGroup) == ["voc-test-1", "voc-test-2"]

        second = await session.get(Concept, "test-estar")
        assert (second.section_id, second.level_basis, second.word_ids) == ("test-2", {"by": "ours"}, ["test-estar-w"])
        assert (second.rules[0]["id"], second.errors, second.found_in) == ("test-estar-1", None, None)
        first = await session.get(Exercise, "test-ser-e1")
        assert (first.concept_id, first.instruction, first.instruction_en) == ("test-ser", "Completa.", "Complete.")
        assert (await session.get(Item, "test-ser-e1-2")).gaps == [
            {"answers": ["soy"], "rules": ["test-ser-1"], "options": ["soy", "es"]}]

    run_in_database(check)


def test_a_gap_practises_the_concepts_of_its_rules(run_in_database):
    async def check(session) -> None:
        await load(session)
        targets = await session.execute(
            select(ItemTarget.item_id, ItemTarget.gap, ItemTarget.position, ItemTarget.concept_id)
            .join(Item).order_by(Item.position, ItemTarget.gap, ItemTarget.position))
        assert [tuple(row) for row in targets] == [
            ("test-ser-e1-1", 0, 0, "test-ser"),
            ("test-ser-e1-2", 0, 0, "test-ser"),
            ("test-estar-e1-1", 0, 0, "test-estar"),
            ("test-estar-e1-1", 0, 1, "test-ser"),
        ]

    run_in_database(check)


def test_phrases_are_marked(run_in_database):
    async def check(session) -> None:
        phrase = word("test-cine", "ir al cine", "to go to the cinema") | {"phrase": True}
        await load(session, model(section("test-1", [concept("test-ser")], words=[word("test-ir", "ir", "to go"), phrase])))
        assert [(row.id, row.phrase) for row in await session.scalars(select(Word).where(Word.active).order_by(Word.position))] == [
            ("test-ir", False), ("test-cine", True), ("test-ser-w", False)]

    run_in_database(check)


def test_words_belong_to_the_section_that_lists_them_first(run_in_database):
    async def check(session) -> None:
        await load(session)
        words = await session.execute(select(Word.id, Word.es, Word.en, Word.section_id).order_by(Word.position))
        assert [tuple(word) for word in words] == [
            ("test-ser-w", "ser", "to be", "test-1"),
            ("test-w", "aquí", "here", "test-2"),
            ("test-estar-w", "ser", "to be", "test-2"),
        ]
        assert (await session.get(WordGroup, "voc-test-2")).word_ids == ["test-w", "test-ser-w"]

    run_in_database(check)


def test_loading_again_replaces_what_was_there(run_in_database):
    async def check(session) -> None:
        await load(session)

        changed = deepcopy(MODEL)
        first, second = changed["sections"]
        first["concepts"][0]["exercises"][0]["items"][1]["text"] = "Yo ___ alta."
        second["concepts"], second["vocabulary"] = [], []
        await load(session, changed, "v2")

        assert (await session.get(Item, "test-ser-e1-2", populate_existing=True)).text == "Yo ___ alta."
        assert await ids(session, Item) == ["test-ser-e1-1", "test-ser-e1-2"]
        assert list(await session.scalars(select(ItemWord.word_id))) == ["test-ser-w"]
        assert await ids(session, Concept, ~Concept.active) == ["test-estar"]  # kept for learners who practised it
        assert await ids(session, Word, ~Word.active) == ["test-w", "test-estar-w"]  # and for those who met them
        assert set(await session.scalars(select(Version.file_hash))) == {"v1", "v2"}

        await load(session)  # what comes back is switched on again
        assert await ids(session, Concept, Concept.active) == ["test-ser", "test-estar"]
        assert len(await ids(session, Item)) == 3

    run_in_database(check)
