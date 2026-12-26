"""Compares what a learner typed with the accepted answers.

Version 1 only compares text. Later steps (domain rules, language tools, an LLM) will take over the answers
it is unsure about, and return the same Assessment.
"""

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

VERSION = "check-1"  # saved with every result; change it when the same answer could get another verdict

PUNCTUATION = " .,;:!?¿¡…\"'«»“”‘’()-–—"
LONG = 5  # words; from here on there is usually another correct way to say it


@dataclass(frozen=True)
class Issue:
    """A small mistake in one word. It does not change the verdict."""

    kind: Literal["accent", "enye", "opening_mark"]  # é for e, ñ for n, missing ¿ or ¡
    typed: str
    expected: str


@dataclass(frozen=True)
class Assessment:
    verdict: Literal["right", "wrong", "unsure"]  # unsure: show the expected answer, leave mastery as it is
    expected: str
    issues: tuple[Issue, ...] = ()
    checker: str = VERSION


def check_gap(answer: str, accepted: Sequence[str], choices: Sequence[str] = ()) -> Assessment:
    """Check one gap. choices are the options or word bank the learner sees, if there are any."""
    matches = [(issues, text) for text in accepted if (issues := find_issues(answer, text)) is not None]
    if matches:
        issues, expected = min(matches, key=lambda match: len(match[0]))
        picked_another = issues and any(find_issues(answer, choice) == () for choice in choices)
        if not picked_another:
            return Assessment("right", expected, issues)

    could_be_right = words(answer) and not choices and any(len(words(text)) >= LONG for text in accepted)
    return Assessment("unsure" if could_be_right else "wrong", accepted[0])


def find_issues(answer: str, expected: str) -> tuple[Issue, ...] | None:
    """The small mistakes in an answer that is otherwise as expected, or None when it is something else."""
    answer_words, expected_words = words(answer), words(expected)
    if len(answer_words) != len(expected_words):
        return None
    issues = []
    for typed, wanted in zip(answer_words, expected_words):
        if wanted[0] in "¿¡" and typed[0] != wanted[0]:
            issues.append(Issue("opening_mark", bare(typed), wanted[0] + bare(wanted)))
        kinds = compare_letters(bare(typed).lower(), bare(wanted).lower())
        if kinds is None:
            return None
        issues += [Issue(kind, bare(typed), bare(wanted)) for kind in kinds]
    return tuple(issues)


def compare_letters(typed: str, wanted: str) -> list[str] | None:
    if len(typed) != len(wanted):
        return None
    kinds = []
    for a, b in zip(typed, wanted):
        if a == b:
            continue
        if a == "n" and b == "ñ":
            kind = "enye"
        elif without_accent(a) == without_accent(b):
            kind = "accent"
        else:
            return None
        if kind not in kinds:
            kinds.append(kind)
    return kinds


def words(text: str) -> list[str]:
    """Split into words, each still with its punctuation. What is only punctuation is left out, except /."""
    text = unicodedata.normalize("NFC", text)  # é as one character, however it was typed
    return [word for word in text.replace("/", " / ").split() if bare(word)]


def bare(word: str) -> str:
    return word.strip(PUNCTUATION)


def without_accent(letter: str) -> str:
    return letter if letter == "ñ" else unicodedata.normalize("NFD", letter)[0]
