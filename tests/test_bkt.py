import pytest

from app.learner import bkt


def test_example_from_the_learner_model_design():
    """Notion, Learner model, 3.4: 'Nosotros ___ (querer) ir al cine', concept at 0.60."""
    assert bkt.update(0.60, correct=False, guess=0.10) == pytest.approx(0.2714, abs=0.0001)
    assert bkt.update(0.60, correct=True, guess=0.10) == pytest.approx(0.9414, abs=0.0001)


def test_a_right_answer_that_is_easy_to_guess_counts_less():
    typed = bkt.update(0.40, correct=True, guess=0.10)
    one_of_two = bkt.update(0.40, correct=True, guess=0.50)
    assert 0.40 < one_of_two < typed


def test_a_new_concept_rises_even_after_a_wrong_answer():
    """Not a mistake: BKT assumes that the learner may learn something from every exercise."""
    assert bkt.update(bkt.START, correct=False, guess=0.10) == pytest.approx(0.1604, abs=0.0001)


def test_wrong_answers_still_count_after_many_right_ones():
    p_known = bkt.START
    for _ in range(50):
        p_known = bkt.update(p_known, correct=True, guess=0.10)
    assert p_known == bkt.HIGHEST
    for _ in range(2):
        p_known = bkt.update(p_known, correct=False, guess=0.10)
    assert p_known < 0.95


def test_guess_and_slip_must_make_sense():
    """Otherwise a right answer would lower the estimate."""
    with pytest.raises(ValueError):
        bkt.update(0.50, correct=True, guess=0.95)


def test_mastery_needs_a_high_estimate_enough_gaps_and_two_exercises():
    assert bkt.is_mastered(0.95, gaps=3, exercises=2)
    assert not bkt.is_mastered(0.94, gaps=3, exercises=2)
    assert not bkt.is_mastered(0.99, gaps=2, exercises=2)
    assert not bkt.is_mastered(0.99, gaps=10, exercises=1)  # lines of one exercise look alike


@pytest.mark.parametrize(("accepted", "choices", "guess"), [
    (["soy"], [], 0.10),  # typed
    (["el"], ["el", "la", "los", "las"], 0.25),
    (["Hay"], ["hay", "está", "están"], 1 / 3),
    (["muchos", "pocos"], ["muchos", "pocos", "muy"], 0.50),  # never higher
    (["tengo"], ["tener", "ser"], 0.10),  # only infinitives to choose from, so it is typed
])
def test_guess_chance(accepted, choices, guess):
    assert bkt.guess_chance(accepted, choices) == pytest.approx(guess)
