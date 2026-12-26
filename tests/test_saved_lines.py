from datetime import date, timedelta
from itertools import count

from app.generation.saved_lines import Line, first_lessons, pick_lines
from app.pedagogy.teacher import Decision

TODAY = date(2027, 1, 15)
DAY = timedelta(days=1)


def book(*exercises):
    """Lines from (exercise, lesson, concept of each line) in book order. Exercises called test-... are end-of-unit tests."""
    position = count()
    return [Line(f"{name}-{n}", name, next(position), lesson, (concept,), in_test=name.startswith("test"))
            for name, lesson, concepts in exercises for n, concept in enumerate(concepts, 1)]


def seen(lines, *ids, on=TODAY - 5 * DAY):
    return [Line(**{**vars(line), "last_seen": on}) if line.id in ids else line for line in lines]


def about(concept, *fill_with, lesson=9):
    return Decision("practise", (concept,), fill_with, lesson, "")


def recap(*concepts, fill_with=(), lesson=9):
    return Decision("recap", concepts, fill_with, lesson, "")


def picked(decision, lines):
    return [line.id for line in pick_lines(decision, lines, TODAY)]


def test_five_lines_of_one_exercise_in_book_order():
    lines = book(("e1", 0, "aa"), ("e2", 0, "a" * 7), ("e3", 0, "bbbbb"))
    assert picked(about("a"), lines) == ["e2-1", "e2-2", "e2-3", "e2-4", "e2-5"]


def test_new_lines_come_before_seen_ones():
    lines = seen(book(("e1", 0, "a" * 7)), "e1-1", "e1-2", "e1-3", on=TODAY - 20 * DAY)
    assert picked(about("a"), lines) == ["e1-1", "e1-4", "e1-5", "e1-6", "e1-7"]
    fresh_elsewhere = [*lines, *[Line(f"e2-{n}", "e2", 100 + n, 0, ("a",)) for n in range(1, 6)]]
    assert picked(about("a"), fresh_elsewhere) == ["e2-1", "e2-2", "e2-3", "e2-4", "e2-5"]


def test_a_line_comes_back_after_two_weeks():
    lines = book(("e1", 0, "a"))
    assert picked(about("a"), seen(lines, "e1-1", on=TODAY - 13 * DAY)) == []
    assert picked(about("a"), seen(lines, "e1-1", on=TODAY - 14 * DAY)) == ["e1-1"]


def test_lines_of_later_lessons_are_not_used():
    lines = book(("e1", 0, "aa"), ("e2", 3, "aaaaa"))
    assert picked(about("a", lesson=2), lines) == ["e1-1", "e1-2"]


def test_a_second_exercise_about_the_concept_comes_before_other_concepts():
    lines = book(("e1", 0, "aaa"), ("e2", 0, "ab"), ("e3", 0, "bbbbb"))
    assert picked(about("a", "b"), lines) == ["e1-1", "e1-2", "e1-3", "e2-1", "e2-2"]


def test_tests_are_kept_for_recaps_as_long_as_possible():
    lines = book(("test-1", 0, "aaaaa"), ("e1", 0, "aa"))
    assert picked(about("a"), lines)[:2] == ["e1-1", "e1-2"]
    assert picked(recap("a"), lines) == ["test-1-1"]


def test_filling_up_goes_round_the_concepts():
    lines = book(("e1", 0, "a"), ("e2", 0, "bbb"), ("e3", 0, "ccc"))
    assert picked(about("a", "b", "c"), lines) == ["e1-1", "e2-1", "e3-1", "e2-2", "e3-2"]


def test_a_recap_has_one_line_per_concept_and_is_then_filled_up():
    lines = book(("test-1", 0, "abcabc"), ("e1", 0, "dddd"))
    assert picked(recap("c", "a", fill_with=("d",)), lines) == ["test-1-3", "test-1-1", "e1-1", "e1-2", "e1-3"]


def test_a_recap_may_repeat_a_line_but_not_on_the_same_day():
    lines = seen(book(("e1", 0, "a"), ("e2", 0, "b")), "e1-1", on=TODAY - 2 * DAY)
    assert picked(recap("a", "b"), lines) == ["e1-1", "e2-1"]
    assert picked(recap("a", "b"), seen(lines, "e1-1", on=TODAY)) == ["e2-1"]


def test_a_recap_prefers_the_line_they_saw_longest_ago():
    lines = seen(seen(book(("e1", 0, "aa")), "e1-1", on=TODAY - 3 * DAY), "e1-2", on=TODAY - 9 * DAY)
    assert picked(recap("a"), lines) == ["e1-2"]


def test_a_line_with_two_concepts_is_used_once():
    lines = [Line("e1-1", "e1", 0, 0, ("a", "b"))]
    assert picked(recap("a", "b"), lines) == ["e1-1"]


def test_the_teacher_learns_where_there_are_free_lines():
    lines = seen(book(("e1", 1, "aab"), ("e2", 4, "a")), "e1-1", "e1-2", "e1-3")
    assert first_lessons(lines, TODAY) == {"a": 4}
    assert first_lessons(lines, TODAY + 10 * DAY) == {"a": 1, "b": 1}
