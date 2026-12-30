import random
from datetime import date, timedelta

import pytest

from app.learner import bkt, reviews
from app.pedagogy.teacher import ConceptState, Given, choose

TODAY = date(2027, 1, 15)
DAY = timedelta(days=1)


def untouched(id, section=0, lines_from=0):
    return ConceptState(id, section, lines_from)


def in_progress(id, p_known=0.5, section=0, lines_from=0, exercises=1, last=TODAY):
    return ConceptState(id, section, lines_from, gaps=5, exercises=exercises, last_exercise=last, p_known=p_known)


def mastered(id, due, section=0):
    return ConceptState(id, section, 0, gaps=10, exercises=2, last_exercise=TODAY - DAY, p_known=0.98, mastered=True,
                        review_due=due)


def what(decision):
    return decision.kind, decision.concept_ids


def test_the_first_exercise_is_the_first_concept():
    decision = choose([untouched("a"), untouched("b")], [], TODAY)
    assert what(decision) == ("new", ("a",))
    assert (decision.section, decision.fill_with, decision.teacher) == (0, (), "teacher-1")


def test_new_concepts_come_until_three_are_in_progress():
    two = [in_progress("a"), in_progress("b")]
    assert what(choose([*two, untouched("c")], [], TODAY)) == ("new", ("c",))
    three = [*two, in_progress("c", 0.3)]
    assert what(choose([*three, untouched("d")], [], TODAY)) == ("practise", ("c",))


def test_the_weakest_concept_is_practised_but_not_twice_in_a_row():
    concepts = [in_progress("a", 0.6), in_progress("b", 0.2), in_progress("c", 0.4)]
    assert what(choose(concepts, [], TODAY)) == ("practise", ("b",))
    assert what(choose(concepts, [Given("practise", "b")], TODAY)) == ("practise", ("c",))


def test_the_next_section_waits_until_this_one_is_done():
    later = untouched("later", section=1, lines_from=1)
    assert what(choose([in_progress("a"), later], [], TODAY)) == ("practise", ("a",))
    decision = choose([mastered("a", TODAY + DAY), later], [], TODAY)
    assert (what(decision), decision.section) == (("new", ("later",)), 1)
    # only the concept they just did is left: go on instead of repeating it
    assert what(choose([in_progress("a"), later], [Given("practise", "a")], TODAY)) == ("new", ("later",))


def test_a_concept_without_lines_does_not_block_anything():
    no_lines = [in_progress(id, 0.1, lines_from=None) for id in "abc"]
    assert what(choose([*no_lines, untouched("d")], [], TODAY)) == ("new", ("d",))


def test_lines_of_later_sections_have_to_wait():
    concepts = [untouched("a", section=0, lines_from=2), untouched("b", section=1, lines_from=1)]
    assert what(choose(concepts, [], TODAY)) == ("new", ("b",))


def test_due_concepts_are_revised_first_most_overdue_first():
    concepts = [mastered("a", TODAY), mastered("b", TODAY - 3 * DAY), mastered("c", TODAY + DAY), in_progress("d")]
    decision = choose(concepts, [], TODAY)
    assert what(decision) == ("recap", ("b", "a"))
    assert decision.fill_with == ("c", "d")


def test_a_recap_waits_for_three_concepts_but_not_longer_than_two_days():
    others = [in_progress("x"), mastered("y", TODAY + DAY)]
    two, three = [mastered(id, TODAY) for id in "ab"], [mastered(id, TODAY) for id in "abc"]
    assert choose([*two, *others], [], TODAY).kind == "practise"
    assert what(choose([*three, *others], [], TODAY)) == ("recap", ("a", "b", "c"))
    assert choose([mastered("a", TODAY - DAY), *others], [], TODAY).kind == "practise"
    assert what(choose([mastered("a", TODAY - 2 * DAY), *others], [], TODAY)) == ("recap", ("a",))


def test_a_learner_never_goes_back_to_an_earlier_section():
    """Some concepts only have lines in a later section, so their reviews need those sections too."""
    concepts = [mastered("a", TODAY - 2 * DAY), in_progress("b")]
    practise, recap = Given("practise", "b", section=2), Given("recap", section=2)
    assert (choose(concepts, [practise], TODAY).kind, choose(concepts, [practise], TODAY).section) == ("recap", 2)
    assert (choose(concepts, [recap], TODAY).kind, choose(concepts, [recap], TODAY).section) == ("practise", 2)


def test_a_recap_has_at_most_five_concepts():
    assert len(choose([mastered(id, TODAY) for id in "abcdefg"], [], TODAY).concept_ids) == 5


def test_two_other_exercises_come_between_recaps():
    concepts = [mastered("a", TODAY - 2 * DAY), in_progress("b"), in_progress("c")]
    recap, b, c = Given("recap"), Given("practise", "b"), Given("practise", "c")
    assert choose(concepts, [recap], TODAY).kind == "practise"
    assert choose(concepts, [recap, b], TODAY).kind == "practise"
    assert choose(concepts, [recap, b, c], TODAY).kind == "recap"


def test_a_concept_that_stays_hard_rests_for_a_week():
    hard, other = in_progress("hard", 0.2, exercises=4), in_progress("other", 0.6)
    assert what(choose([hard, other], [], TODAY)) == ("practise", ("other",))
    assert what(choose([hard, other], [], TODAY + 7 * DAY)) == ("practise", ("hard",))


def test_short_exercises_are_filled_with_what_was_practised_before():
    concepts = [in_progress("a", 0.2), in_progress("b", 0.6), in_progress("c", 0.4), mastered("d", TODAY + 5 * DAY),
                mastered("e", TODAY + DAY), untouched("f", section=3)]
    assert choose(concepts, [], TODAY).fill_with == ("c", "b", "e", "d")


def test_at_the_end_of_the_book_the_last_concept_may_repeat():
    assert what(choose([in_progress("a")], [Given("practise", "a")], TODAY)) == ("practise", ("a",))


def test_there_may_be_nothing_to_do():
    assert choose([mastered("a", TODAY + DAY)], [], TODAY) is None
    assert choose([mastered("a", TODAY)], [Given("recap")], TODAY).kind == "recap"  # better than nothing, even for one


def test_every_decision_explains_itself():
    assert "0.20" in choose([in_progress("a", 0.2)], [], TODAY).reason


@pytest.mark.parametrize("chance_right", [1.0, 0.8])
def test_a_simulated_learner_gets_through_the_course(chance_right):
    """12 concepts in 6 sections with as many lines as needed, 5 exercises a day."""
    dice = random.Random(1)
    concepts = [ConceptState(f"c{n}", n // 2, n // 2) for n in range(12)]
    step, given, today = {}, [], TODAY
    for number in range(400):
        if number % 5 == 0:
            today += DAY
        decision = choose(concepts, given[-3:], today)
        if decision is None:
            continue
        target = None if decision.kind == "recap" else decision.concept_ids[0]
        in_progress = [c for c in concepts if c.exercises and not c.mastered]
        if decision.kind == "new":
            assert sum(not c.exercises % 4 == 0 for c in in_progress) < 3  # the others are resting
        if target and any(not c.exercises and not c.mastered for c in concepts):
            assert not given or target != given[-1].concept_id
        given.append(Given(decision.kind, target, decision.section))
        for id in decision.concept_ids:
            place = next(n for n, c in enumerate(concepts) if c.id == id)
            c, p_known, right = concepts[place], concepts[place].p_known, True
            for _ in range(1 if decision.kind == "recap" else 5):
                right = dice.random() < chance_right
                p_known = bkt.update(p_known, right, guess=0.10)
            gaps, exercises = c.gaps + 5, c.exercises + (target == id)
            done = bkt.is_mastered(p_known, gaps, max(exercises, 1))
            if done:
                step[id], due = reviews.after(step[id], c.review_due, right, today) if c.mastered else reviews.first(today)
            concepts[place] = ConceptState(id, c.section, c.lines_from, gaps, exercises, today, p_known, done,
                                           due if done else None)
    assert sum(c.mastered for c in concepts) >= 11
    assert {"new", "practise", "recap"} == {exercise.kind for exercise in given}
