"""Bayesian Knowledge Tracing (Corbett & Anderson 1995): how sure we are that a learner knows a concept.

The values are starting guesses from the learner model design in Notion, to be refitted once there is data.
"""

# LATER: forgetting. The estimate does not change with time, so after three months away it is still the same.
# One way: before each update, let it fall quickly at first and level off at about 75%, slower after every good review
# (shape: Matayoshi et al. 2025, JEDM 17(1), maths). Evidence is saved with its time, so this can be added and
# recalculated later. Until then the teacher decides by the calendar when to revise.

from collections.abc import Sequence

VERSION = "bkt-1"  # saved with every update; change it when a value or the formula changes

START = 0.10  # before the first answer
LEARN = 0.15  # chance of learning the concept from one exercise
SLIP = 0.10  # chance of a wrong answer although they know it
GUESS_TYPED = 0.10  # chance of a right answer although they don't know it, when the answer is typed
GUESS_HIGHEST = 0.50  # also when more than half of the choices are right
HIGHEST = 0.999  # at exactly 1, wrong answers could never lower it again

MASTERED_AT = 0.95
MASTERED_GAPS = 3
MASTERED_EXERCISES = 2  # lines of one exercise look alike, so one exercise alone is not enough


def update(p_known: float, correct: bool, guess: float) -> float:
    """Return the new p_known after one graded gap."""
    if guess + SLIP >= 1:
        raise ValueError("guess + slip must be below 1, or a right answer would lower the estimate")

    # 1. What does the answer say about whether they knew it?
    if correct:
        knew_it, did_not = p_known * (1 - SLIP), (1 - p_known) * guess
    else:
        knew_it, did_not = p_known * SLIP, (1 - p_known) * (1 - guess)
    p_known = knew_it / (knew_it + did_not)

    # 2. They may have learned it from this exercise.
    p_known += (1 - p_known) * LEARN
    return min(p_known, HIGHEST)


def guess_chance(accepted: Sequence[str], choices: Sequence[str]) -> float:
    """The chance to pick a right answer blindly. choices are the options or word bank, if there are any.

    A word bank of infinitives for conjugated answers leaves nothing to pick, so those count as typed.
    """
    different = {choice.lower() for choice in choices}
    right = {answer.lower() for answer in accepted} & different
    return min(len(right) / len(different), GUESS_HIGHEST) if right else GUESS_TYPED


def is_mastered(p_known: float, gaps: int, exercises: int) -> bool:
    """gaps and exercises: how many different ones with this concept the learner has answered."""
    return p_known >= MASTERED_AT and gaps >= MASTERED_GAPS and exercises >= MASTERED_EXERCISES
