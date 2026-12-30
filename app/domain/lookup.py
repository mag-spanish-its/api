"""Finds words in the dictionary. Like the rest of the domain it knows nothing about learners."""

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from sqlalchemy import Select, and_, case, exists, func, literal, or_, select, union_all
from sqlalchemy.dialects.postgresql import array_agg
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.dictionary import GRAMMAR, DictionaryEntry, DictionaryForm, WordEntry, bare, one_by_one, plain
from app.domain.tables import Word

RESULTS = 20
WORD, FORM, ENGLISH = range(3)  # what matched, the best first
NAMES_OF_LETTERS = {"a", "alfa", "hache"}  # la hache, although it begins with a stressed a
HAS = ["he", "has", "ha", "hemos", "habéis", "han"]
HAD = ["había", "habías", "había", "habíamos", "habíais", "habían"]

IS_OURS = exists().where(WordEntry.entry_id == DictionaryEntry.id)
MEANINGS = func.cardinality(DictionaryEntry.english)  # 0 when all are hidden


@dataclass(frozen=True)
class Reading:
    """What a written form can be."""

    entry: DictionaryEntry
    labels: list[str]  # empty when it is the word itself


@dataclass
class Found:
    entry_ids: list[str]  # a word can be several parts of speech, the best match first
    word: str
    pos: list[str]
    en: str = ""

    @property
    def entry_id(self) -> str:
        return self.entry_ids[0]


async def readings(session: AsyncSession, form: str) -> list[Reading]:
    """Our vocabulary first, then the words with the most meanings. Also for a word with a capital at the start of a sentence."""
    spellings = {form, form.lower()}
    rows = await session.execute(
        select(DictionaryEntry, array_agg(DictionaryForm.label).filter(DictionaryForm.label.is_not(None)))
        .outerjoin(DictionaryForm, (DictionaryForm.entry_id == DictionaryEntry.id) & (DictionaryForm.plain == plain(form))
                   & DictionaryForm.form.in_(spellings))
        .where(DictionaryEntry.id.in_(entries_with({plain(form)})),
               or_(DictionaryEntry.word.in_(spellings), DictionaryForm.form.is_not(None)))
        .group_by(DictionaryEntry.id).order_by(IS_OURS.desc(), MEANINGS.desc(), DictionaryEntry.id)
    )
    return [Reading(entry, [] if entry.word in spellings else sorted(labels, key=usefulness)) for entry, labels in rows]


def entries_with(texts: Collection[str]) -> Select:
    """The ids of all entries with one of these texts as the word or a form of it. The texts have to be plain."""
    return select(DictionaryEntry.id).where(DictionaryEntry.plain.in_(texts)).union(
        select(DictionaryForm.entry_id).where(DictionaryForm.plain.in_(texts)))


def begins_with(column, start: str):
    """Like LIKE 'start%', but it always uses the index. LIKE does not when Postgres reuses the plan of an earlier search."""
    return and_(column.op("~>=~", is_comparison=True)(start), column.op("~<~", is_comparison=True)(start + "\U0010ffff"))


def usefulness(label: str) -> tuple:
    return label.startswith("vos,"), "command" in label, label


def article_of(entry: DictionaryEntry) -> str | None:
    """la mochila, el/la turista, las gafas, and el agua, although it is feminine: it begins with a stressed a."""
    if entry.pos != "noun" or not entry.gender:
        return None
    only_plural = all("plural-only" in meaning["labels"] for meaning in entry.meanings)
    stressed_a = (entry.ipa or "").startswith("/ˈa") and entry.word not in NAMES_OF_LETTERS
    masculine, feminine = ("los", "las") if only_plural else ("el", "el" if stressed_a else "la")
    return "/".join(dict.fromkeys(article for gender, article in (("masculine", masculine), ("feminine", feminine))
                                  if gender in entry.gender.split(" or ")))


def with_perfect(inflection: dict) -> dict:
    """Adds he querido, había querido and so on, for the persons that the verb has."""
    if "participle" not in inflection or "present" not in inflection:
        return inflection
    return inflection | {name: [f"{form} {inflection['participle']}" if present else None
                                for form, present in zip(haber, inflection["present"])]
                         for name, haber in (("perfect", HAS), ("pluperfect", HAD))}


async def search(session: AsyncSession, text: str) -> list[Found]:
    """Spanish words, their forms and English meanings, the best first. domain/dictionary.md explains the order."""
    start, english = plain(text.strip()), one_by_one(text)
    if not start:
        return []
    entry, form = DictionaryEntry, DictionaryForm

    def match(id, exact: bool, kind: int, detail=literal(0)) -> Select:
        return select(id.label("id"), literal(exact).label("exact"), literal(kind).label("kind"), detail.label("detail"))

    matches = [match(entry.id, True, WORD, case((func.lower(entry.word) == text.strip().lower(), 0), else_=1)).where(entry.plain == start),
               match(form.entry_id, True, FORM).where(form.plain == start)]
    if english:
        matches.append(match(entry.id, True, ENGLISH, func.array_position(entry.english, english[0]))
                       .where(entry.english.contains(english[:1])))
    if len(start) >= 2:
        matches.append(match(entry.id, False, WORD).where(begins_with(entry.plain, start), MEANINGS > 0))
    if len(start) >= 3:
        matches.append(match(form.entry_id, False, FORM).where(begins_with(form.plain, start)).distinct())
    found = union_all(*matches).subquery()

    is_grammar = and_(found.c.exact, found.c.kind == WORD, found.c.detail == 0, entry.pos.in_(GRAMMAR))  # de, but not dé
    order = (found.c.exact.desc(), or_(IS_OURS, is_grammar).desc(), found.c.kind, entry.word.contains(" "), found.c.detail, MEANINGS.desc(), entry.id)
    rank = func.row_number().over(order_by=order).label("rank")
    ranked = select(entry.id, entry.word, entry.pos, rank).join(found, found.c.id == entry.id).subquery()
    best = func.min(ranked.c.rank)
    by_entry = select(ranked.c.id, ranked.c.word, ranked.c.pos, best.label("rank")).group_by(
        ranked.c.id, ranked.c.word, ranked.c.pos).subquery()
    words = (await session.execute(
        select(by_entry.c.word, array_agg(by_entry.c.id), array_agg(by_entry.c.pos), array_agg(by_entry.c.rank))
        .group_by(by_entry.c.word).order_by(func.min(by_entry.c.rank)).limit(RESULTS)
    )).all()

    results = []
    for word, ids, parts, ranks in words:
        in_order = sorted(zip(ranks, ids, parts))
        results.append(Found([id for _, id, _ in in_order], word, list(dict.fromkeys(pos for *_, pos in in_order))))
    english_of = await translations(session, [result.entry_id for result in results])
    for result in results:
        result.en = english_of[result.entry_id]
    return results


async def translations(session: AsyncSession, entry_ids: Sequence[str]) -> dict[str, str]:
    """A short one for every entry: ours if there is one, otherwise the first meaning without what is in brackets."""
    ours: dict[str, list[str]] = {}
    same: dict[str, list[str]] = {}  # hay and haber are one entry, called haber
    for entry_id, entry_word, es, en in await session.execute(
        select(WordEntry.entry_id, DictionaryEntry.word, Word.es, Word.en).join(Word, WordEntry.word_id == Word.id)
        .join(DictionaryEntry, WordEntry.entry_id == DictionaryEntry.id)
        .where(WordEntry.entry_id.in_(entry_ids)).order_by(Word.position)
    ):
        ours.setdefault(entry_id, []).append(en)
        if bare(es) == entry_word:
            same.setdefault(entry_id, []).append(en)
    return await first_meanings(session, entry_ids, hidden_too=True) | {id: ", ".join(dict.fromkeys(en)) for id, en in (ours | same).items()}


async def first_meanings(session: AsyncSession, entry_ids: Collection[str], hidden_too: bool = False) -> dict[str, str]:
    """Without what is in brackets. An entry with only hidden meanings is left out, unless hidden_too."""
    found = {}
    for id, meanings in await session.execute(
        select(DictionaryEntry.id, DictionaryEntry.meanings).where(DictionaryEntry.id.in_(entry_ids))
    ):
        shown = [meaning["en"] for meaning in meanings if not meaning["hidden"]] or [meanings[0]["en"]] * hidden_too
        if shown:
            found[id] = re.sub(r"\s*(\([^)]*\)|\[[^]]*\])", "", shown[0]).strip(" ,;") or shown[0]
    return found
