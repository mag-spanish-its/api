"""The translations to show when a learner points at a word. Made for all lines of an exercise at once, before they ask.

Only single words that are worth looking up: "ir al cine" has a translation for ir and one for cine.
"""

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.dictionary import GRAMMAR, DictionaryEntry, DictionaryForm, WordEntry, bare, is_variant, plain
from app.domain.lookup import MEANINGS, first_meanings
from app.domain.tables import Word

# They mean little without the grammar, and that is taught by the concepts
SMALL_WORDS = frozenset("el la los las lo un una unos unas al del a de que me te se nos os le les".split())


class Sentence(Protocol):
    text: str  # gaps are written as ___, and a hint stands behind its gap: ___ (to be)
    answers: list[list[str]]  # for every gap
    word_ids: list[str]  # the vocabulary words in it


@dataclass(frozen=True)
class Translated:
    start: int  # place in the text
    end: int
    en: str
    entry_id: str  # to open it in the dictionary


@dataclass(frozen=True)
class Reading:
    """What a written word can be."""

    entry_id: str
    pos: str
    is_form: bool  # quiero is a form of querer
    ours: tuple[tuple[str, str, str], ...]  # id, spelling and translation of our words for it


async def translate(session: AsyncSession, sentences: Sequence[Sentence]) -> list[list[Translated]]:
    """For every sentence its words, in order. Small words, names and words that we do not know are left out."""
    hints = [hints_in(sentence) for sentence in sentences]
    tokens = [[match for match in re.finditer(r"\w+", sentence.text) if not re.search(r"[\d_]", match[0])] for sentence in sentences]
    texts = {match[0] for found in tokens for match in found}
    texts |= {word for found in hints for _, _, answers in found for answer in answers for word in re.findall(r"\w+", answer)}
    readings = await load_readings(session, texts)

    def is_spanish(hint: str, answers: list[str]) -> bool:
        """hablar for hablo. The others are English, also those that look Spanish: has, come, red"""
        of_answers = {reading.entry_id for answer in answers for word in re.findall(r"\w+", answer) for reading in readings[word.lower()]}
        return any(reading.entry_id in of_answers for reading in readings[hint.lower()])

    chosen = []
    for sentence, found, places in zip(sentences, tokens, hints):
        english = [(start, end) for start, end, answers in places if not is_spanish(sentence.text[start:end], answers)]
        chosen.append([(match, reading) for match in found
                       if not any(start <= match.start() < end for start, end in english)
                       and (reading := choose(sentence, match, readings))])
    unknown = {reading.entry_id for found in chosen for _, reading in found if not reading.ours}
    meanings = await first_meanings(session, unknown)
    return [[Translated(match.start(), match.end(), en, reading.entry_id) for match, reading in found
             if (en := our_translation(reading, match[0], sentence.word_ids) or meanings.get(reading.entry_id))]
            for sentence, found in zip(sentences, chosen)]


def hints_in(sentence: Sentence) -> list[tuple[int, int, list[str]]]:
    """Where the hints are, without their brackets, and the answers of their gaps. A hint can have brackets inside."""
    places = []
    for number, gap in enumerate(re.finditer(r"_{3,}", sentence.text)):
        start = gap.end() + 2
        if sentence.text[gap.end():start] != " (":
            continue
        depth = 1
        end = start
        while end < len(sentence.text) and depth:
            depth += {"(": 1, ")": -1}.get(sentence.text[end], 0)
            end += 1
        places.append((start, end - 1 if not depth else end, sentence.answers[number] if number < len(sentence.answers) else []))
    return places


async def load_readings(session: AsyncSession, texts: set[str]) -> dict[str, list[Reading]]:
    """By how it is written, the words themselves before the forms of others, then the ones with the most meanings."""
    spellings = texts | {text.lower() for text in texts}
    searched = {plain(text) for text in spellings}
    entry = DictionaryEntry
    rows = [(word, id, pos, False) for word, id, pos in await session.execute(
        select(entry.word, entry.id, entry.pos).where(entry.plain.in_(searched), entry.word.in_(spellings)).order_by(MEANINGS.desc(), entry.id))]
    forms = (await session.execute(
        select(DictionaryForm.form, DictionaryForm.label, entry.id, entry.pos).join(entry, DictionaryForm.entry_id == entry.id)
        .where(DictionaryForm.plain.in_(searched), DictionaryForm.form.in_(spellings)).order_by(MEANINGS.desc(), entry.id))).all()
    rows += [(form, id, pos, True) for form, label, id, pos in forms if not is_variant(label)]
    known = {text for text, *_ in rows}
    rows += [(form, id, pos, True) for form, _, id, pos in forms if form not in known]  # vídeo is only another way to write video

    ours = defaultdict(list)
    for entry_id, word_id, es, en in await session.execute(
        select(WordEntry.entry_id, Word.id, Word.es, Word.en).join(Word, WordEntry.word_id == Word.id)
        .where(WordEntry.entry_id.in_({id for _, id, *_ in rows}), Word.active, ~Word.phrase).order_by(Word.position)
    ):
        ours[entry_id].append((word_id, bare(es).lower(), en))
    readings = defaultdict(list)
    for text, id, pos, is_form in rows:
        reading = Reading(id, pos, is_form, tuple(ours[id]))
        if reading not in readings[text]:
            readings[text].append(reading)
    return readings


def choose(sentence: Sentence, match: re.Match, readings: dict[str, list[Reading]]) -> Reading | None:
    if match[0].lower() in SMALL_WORDS:
        return None
    reading = most_likely(sentence, match, readings)
    is_name = reading and reading.pos in ("name", "character") and not reading.ours  # Ana, but not España
    return None if is_name else reading


def most_likely(sentence: Sentence, match: re.Match, readings: dict[str, list[Reading]]) -> Reading | None:
    text = match[0]
    exact, small = readings[text], readings[text.lower()]
    starts_sentence = re.search(r"(^|[.:?!¿¡–—\"«→]\s*|\n)$", sentence.text[:match.start()])
    if text != text.lower() and exact and not starts_sentence:
        return exact[0]  # Marta is a name, not a marten
    found = small + [reading for reading in exact if reading not in small]
    grammar = [reading for reading in found if reading.pos in GRAMMAR and not reading.is_form]
    in_line = [reading for reading in found if any(word_id in sentence.word_ids for word_id, *_ in reading.ours)]
    our_words = [reading for reading in found if reading.ours]
    names = [reading for reading in exact if text != text.lower()]
    return next(iter(in_line or our_words or grammar or names or found), None)


def our_translation(reading: Reading, text: str, word_ids: Sequence[str]) -> str:
    """Several of our words can be one entry: muy and mucho, or la cocina (kitchen) and la cocina (cuisine)."""
    linked = [word for word in reading.ours if word[0] in word_ids] or reading.ours
    same = [word for word in linked if word[1] == text.lower()] or linked
    return ", ".join(dict.fromkeys(en for *_, en in same))
