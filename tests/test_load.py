from copy import deepcopy

from helpers import book, concept, exercise, item, lesson, word
from sqlalchemy import select

from app.domain.load import load_textbook
from app.domain.tables import Book, Concept, Exercise, Item, ItemTarget, ItemWord, Lesson, Word


BOOK = book(
    lesson([concept("test-ser")], [
        exercise("p1-1", [
            item("p1-1-1", "Yo ___ Ana y tú ___ Luis.", [["soy"], ["eres"]], [["test-ser"], []], ["test-ser-w"]),
            item("p1-1-2", "Yo ___ alto.", [["soy"]], [["test-ser"]])], word_bank=["soy", "eres"])]),
    lesson([concept("test-estar")], [
        exercise("p2-1", [
            item("p2-1-1", "Yo ___ aquí.", [["estoy"]], [["test-estar", "test-ser"]], ["test-ser-w", "test-w"])])],
           words=[word("test-w", "aquí", "here"), word("test-ser-w", "ser", "to be")]),
)


async def ids(session, table, book_column, *where) -> list[str]:
    return list(await session.scalars(select(table.id).where(book_column.like("test-%"), *where).order_by(table.position)))


def test_loads_the_whole_book_in_order(run_in_database):
    async def check(session) -> None:
        await load_textbook(session, BOOK, "v1")

        loaded = await session.get(Book, "test")
        assert (loaded.title, loaded.file_hash) == ("Libro", "v1")
        assert await ids(session, Lesson, Lesson.id) == ["test-1.1", "test-1.2"]
        assert await ids(session, Concept, Concept.lesson_id) == ["test-ser", "test-estar"]
        assert await ids(session, Exercise, Exercise.id) == ["test-p1-1", "test-p2-1"]
        assert await ids(session, Item, Item.id) == ["test-p1-1-1", "test-p1-1-2", "test-p2-1-1"]

        first_exercise = await session.get(Exercise, "test-p1-1")
        assert (first_exercise.lesson_id, first_exercise.word_bank, first_exercise.example) == ("test-1.1", ["soy", "eres"], None)
        first = await session.get(Item, "test-p1-1-1")
        assert (first.text, first.answers, first.options) == ("Yo ___ Ana y tú ___ Luis.", [["soy"], ["eres"]], None)

        targets = await session.execute(
            select(ItemTarget.item_id, ItemTarget.gap, ItemTarget.position, ItemTarget.concept_id)
            .where(ItemTarget.item_id.like("test-%")).order_by(ItemTarget.item_id, ItemTarget.gap, ItemTarget.position))
        assert [tuple(row) for row in targets] == [
            ("test-p1-1-1", 0, 0, "test-ser"),
            ("test-p1-1-2", 0, 0, "test-ser"),
            ("test-p2-1-1", 0, 0, "test-estar"),
            ("test-p2-1-1", 0, 1, "test-ser"),
        ]

    run_in_database(check)


def test_words_belong_to_the_lesson_that_lists_them_first(run_in_database):
    async def check(session) -> None:
        await load_textbook(session, BOOK, "v1")
        words = await session.execute(select(Word.id, Word.es, Word.en, Word.lesson_id).where(Word.id.like("test-%"))
                                      .order_by(Word.position))
        assert [tuple(word) for word in words] == [
            ("test-ser-w", "ser", "to be", "test-1.1"),
            ("test-w", "aquí", "here", "test-1.2"),
            ("test-estar-w", "ser", "to be", "test-1.2"),
        ]

    run_in_database(check)


def test_words_are_linked_to_their_lines(run_in_database):
    async def check(session) -> None:
        async def links() -> list[tuple]:
            rows = await session.execute(select(ItemWord.item_id, ItemWord.word_id).where(ItemWord.item_id.like("test-%"))
                                         .order_by(ItemWord.item_id, ItemWord.word_id))
            return [tuple(row) for row in rows]

        await load_textbook(session, BOOK, "v1")
        assert await links() == [("test-p1-1-1", "test-ser-w"), ("test-p2-1-1", "test-ser-w"), ("test-p2-1-1", "test-w")]

        changed = deepcopy(BOOK)
        second = changed["units"][0]["lessons"][1]
        second["exercises"][0]["items"][0]["words"] = ["test-ser-w"]
        second["vocabulary"] = []
        await load_textbook(session, changed, "v2")
        assert await links() == [("test-p1-1-1", "test-ser-w"), ("test-p2-1-1", "test-ser-w")]
        assert (await session.get(Word, "test-w", populate_existing=True)).active is False  # kept for learners who met it

    run_in_database(check)


def test_loading_again_updates_changes_and_switches_off_what_was_removed(run_in_database):
    async def check(session) -> None:
        await load_textbook(session, BOOK, "v1")

        changed = deepcopy(BOOK)
        lessons = changed["units"][0]["lessons"]
        lessons[0]["exercises"][0]["items"][1]["text"] = "Yo ___ alta."
        lessons[1]["exercises"] = []
        await load_textbook(session, changed, "v2")

        assert (await session.get(Book, "test", populate_existing=True)).file_hash == "v2"
        assert (await session.get(Item, "test-p1-1-2", populate_existing=True)).text == "Yo ___ alta."
        assert await ids(session, Item, Item.id, Item.active) == ["test-p1-1-1", "test-p1-1-2"]
        assert await ids(session, Item, Item.id, ~Item.active) == ["test-p2-1-1"]
        assert await ids(session, Exercise, Exercise.id, ~Exercise.active) == ["test-p2-1"]

        await load_textbook(session, BOOK, "v1")  # what comes back is switched on again
        assert await ids(session, Item, Item.id, Item.active) == ["test-p1-1-1", "test-p1-1-2", "test-p2-1-1"]

    run_in_database(check)
