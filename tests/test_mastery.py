from datetime import date, timedelta

from app.learner import bkt, reviews
from app.learner.mastery import new_mastery, practised

TODAY = date(2027, 1, 15)
DAY = timedelta(days=1)
RIGHT, WRONG = (True, 0.10), (False, 0.10)


def test_every_gap_changes_the_estimate_in_turn():
    row = new_mastery(1, "a")
    changes = practised(row, [RIGHT, WRONG], TODAY)
    first = bkt.update(bkt.START, True, 0.10)
    second = bkt.update(first, False, 0.10)
    assert changes == [(bkt.START, first), (first, second)]
    assert (row.p_known, row.n_obs, row.n_correct, row.n_exercises) == (second, 2, 1, 1)


def test_one_exercise_is_not_enough_for_mastery():
    row = new_mastery(1, "a")
    practised(row, [RIGHT] * 5, TODAY)
    assert row.p_known > 0.95
    assert (row.mastered_at, row.review_due, row.review_step) == (None, None, None)

    practised(row, [RIGHT], TODAY + DAY)
    assert row.mastered_at is not None
    assert (row.review_step, row.review_due) == (0, TODAY + 3 * DAY)


def mastered_concept():
    row = new_mastery(1, "a")
    practised(row, [RIGHT] * 5, TODAY)
    practised(row, [RIGHT] * 5, TODAY)
    return row


def test_a_right_review_moves_the_next_one_further_away():
    row = mastered_concept()
    since = row.mastered_at
    practised(row, [RIGHT], row.review_due)
    assert (row.review_step, row.review_due) == (1, TODAY + 9 * DAY)
    assert row.mastered_at == since


def test_a_wrong_answer_brings_the_review_back():
    row = mastered_concept()
    practised(row, [RIGHT], TODAY + 2 * DAY)
    practised(row, [RIGHT, WRONG], TODAY + 9 * DAY)
    assert row.mastered_at is not None  # one mistake is not enough to lose it
    assert (row.review_step, row.review_due) == (0, TODAY + 11 * DAY)


def test_mastery_can_be_lost():
    row = mastered_concept()
    practised(row, [WRONG, WRONG], TODAY + 2 * DAY)
    assert row.p_known < 0.95
    assert (row.mastered_at, row.review_due, row.review_step) == (None, None, None)


def test_review_dates_move_further_apart():
    step, due = reviews.first(TODAY)
    gaps = [due - TODAY]
    for _ in range(4):
        today = due
        step, due = reviews.after(step, due, right=True, today=today)
        gaps.append(due - today)
    assert [gap.days for gap in gaps] == [2, 7, 21, 60, 60]


def test_a_wrong_review_starts_again_and_an_early_one_changes_nothing():
    assert reviews.after(2, TODAY, right=False, today=TODAY) == (0, TODAY + 2 * DAY)
    assert reviews.after(2, TODAY + 5 * DAY, right=True, today=TODAY) == (2, TODAY + 5 * DAY)
