from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.access.callers import CurrentLearner
from app.database import Session
from app.domain import lookup
from app.domain.dictionary import DictionaryEntry
from app.tutor.open_answers import locked_entries

router = APIRouter(prefix="/dictionary", tags=["dictionary"])

Text = Annotated[str, Query(max_length=100)]
Persons = list[str | None] | None  # yo, tú, él, nosotros, vosotros, ellos


class SearchResult(BaseModel):
    entry_id: str  # to open it
    word: str
    pos: list[str]  # noun, verb, adj, adv, name ...
    en: str  # our translation if we have one


class SearchResults(BaseModel):
    results: list[SearchResult]
    left_out: bool  # something was found that shows when the open exercise is finished


class Form(BaseModel):
    text: str
    labels: list[str]  # yo, present. Empty when it is the word itself


class Example(BaseModel):
    es: str
    en: str


class Meaning(BaseModel):
    en: str
    labels: list[str]  # transitive, Spain, colloquial ...
    hidden: bool  # vulgar, offensive, old or rare
    examples: list[Example]


class Inflection(BaseModel):
    """Two ways to say the same are in one text: jerséis / jerseys. Empty = there is none, or we do not know it."""

    plural: str | None = None
    feminine: str | None = None
    masculine_plural: str | None = None
    feminine_plural: str | None = None
    participle: str | None = None
    gerund: str | None = None
    stem_change: list[str] | None = None  # e → ie
    present: Persons = None
    preterite: Persons = None
    imperfect: Persons = None
    perfect: Persons = None
    pluperfect: Persons = None
    future: Persons = None
    conditional: Persons = None
    present_subjunctive: Persons = None
    imperfect_subjunctive: Persons = None
    command: Persons = None  # only five: tú, usted, nosotros, vosotros, ustedes


class OtherReading(BaseModel):
    entry_id: str
    word: str
    pos: str
    en: str | None  # the first meaning, empty when all are hidden
    labels: list[str]


class EntryOut(BaseModel):
    id: str
    word: str
    pos: str
    gender: str | None  # masculine, feminine, masculine or feminine
    article: str | None  # of a noun: el, la, el/la, los, las
    ipa: str | None
    locked: bool  # it would give away an answer: no form, inflection or examples until the exercise is finished
    form: Form | None  # the one that was asked for
    meanings: list[Meaning]
    inflection: Inflection | None
    other_readings: list[OtherReading]  # what else the form can be
    source_url: str  # Wiktionary, CC BY-SA


@router.get("")
async def search_dictionary(q: Text, learner: CurrentLearner, session: Session) -> SearchResults:
    """Words by the beginning of the word or one of its forms, or by a whole English meaning. The best first, at most 20."""
    found = await lookup.search(session, q)
    locked = await locked_entries(session, learner.id)
    results = [SearchResult(entry_id=word.entry_id, word=word.word, pos=word.pos, en=word.en)
               for word in found if locked.isdisjoint(word.entry_ids)]
    return SearchResults(results=results, left_out=len(results) < len(found))


@router.get("/{entry_id:path}", responses={404: {"description": "No such entry"}})
async def get_dictionary_entry(entry_id: str, learner: CurrentLearner, session: Session, form: Text | None = None) -> EntryOut:
    """Everything about a word. form: how it was written where the learner saw it."""
    entry = await session.get(DictionaryEntry, entry_id)
    if not entry:
        raise HTTPException(404, "There is no dictionary entry with this id")
    locked = await locked_entries(session, learner.id)
    is_locked = entry.id in locked
    readings = await lookup.readings(session, form) if form else []
    this = next((reading for reading in readings if reading.entry.id == entry.id), None)
    others = [reading for reading in readings if reading is not this and reading.entry.id not in locked]
    meanings = await lookup.first_meanings(session, [other.entry.id for other in others])
    return EntryOut(
        id=entry.id, word=entry.word, pos=entry.pos, gender=entry.gender, article=lookup.article_of(entry), ipa=entry.ipa,
        locked=is_locked,
        form=Form(text=form, labels=this.labels) if this and not is_locked else None,
        meanings=[Meaning(**meaning | {"examples": []} if is_locked else meaning) for meaning in entry.meanings],
        inflection=None if is_locked else Inflection(**lookup.with_perfect(entry.inflection)),
        other_readings=[OtherReading(entry_id=other.entry.id, word=other.entry.word, pos=other.entry.pos,
                                     en=meanings.get(other.entry.id), labels=other.labels) for other in others],
        source_url=f"https://en.wiktionary.org/wiki/{quote(entry.word)}#Spanish",
    )
