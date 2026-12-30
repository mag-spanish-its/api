"""Every Spanish word from Wiktionary, to look up. Filled by load_dictionary.py, read-only while the app runs.

It only explains words. What is taught is in tables.py, and what learners did refers to words.id, never to an entry here.
"""

import re
import unicodedata
from typing import Any

from sqlalchemy import ForeignKey, Index, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.domain.tables import SCHEMA, Word


def plain(text: str) -> str:
    """How it is searched: Niño -> nino"""
    return "".join(letter for letter in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(letter))


GRAMMAR = ("article", "pron", "prep", "conj", "det", "contraction", "adv", "particle")  # parts of speech with few, very common words
VARIANT = re.compile(r"(alternative|misspelling|(obsolete|archaic|dated|rare|superseded|nonstandard|pronunciation|eye dialect) (form|spelling)"
                     r"|abbreviation|initialism|clipping)")


def is_variant(label: str) -> bool:
    """Not a form of the word but another way to write it, often a wrong one: a is a "misspelling of ha"."""
    return VARIANT.match(label) is not None


def bare(es: str) -> str:
    """The word itself in our vocabulary: el/la señor(a) -> señor, nuevo/-a -> nuevo, ¡Hola! -> Hola. A phrase stays whole."""
    without = re.sub(r"^(el/la|los/las|el|la|los|las) |/-\w+|\s?\([^)]*\)", "", es).strip()
    spellings = [spelling.strip(" ¡!¿?") for spelling in without.split("/")]
    return without if any(" " in spelling for spelling in spellings) else spellings[0]


def one_by_one(english: str) -> list[str]:
    """The meanings in a text, as they are searched: "to desire, to want (something)" -> desire, want"""
    parts = re.split(r"[,;]", re.sub(r"\([^)]*\)", "", english.lower()))
    return [part for part in (" ".join(part.split()).removeprefix("to ") for part in parts) if part]


def by_beginning(table: str) -> Index:
    """Finds plain by its first letters too, which a normal index cannot do."""
    return Index(f"ix_{table}_plain", "plain", postgresql_ops={"plain": "text_pattern_ops"})


class DictionaryEntry(Base):
    """One word as one part of speech."""

    __tablename__ = "dictionary_entries"
    __table_args__ = (by_beginning(__tablename__), Index(None, "english", postgresql_using="gin"), SCHEMA)

    id: Mapped[str] = mapped_column(primary_key=True)  # querer-verb, actor-noun-2
    word: Mapped[str]
    plain: Mapped[str]
    pos: Mapped[str]  # part of speech, as Wiktionary calls it: noun, verb, adj, adv, name ...
    gender: Mapped[str | None]  # masculine, feminine, masculine or feminine
    ipa: Mapped[str | None]
    meanings: Mapped[list[Any]]  # {en, labels, hidden, examples: [{es, en}]}, hidden = vulgar, obsolete or rare
    english: Mapped[list[str]] = mapped_column(ARRAY(Text))  # the meanings one by one, without the hidden ones, for search
    # Verb: lists of six for present, preterite and so on, five commands (tú, usted, nosotros, vosotros, ustedes),
    # participle, gerund, stem_change. Others: plural, feminine, masculine_plural, feminine_plural. Only what there is
    inflection: Mapped[dict[str, Any]]


class DictionaryForm(Base):
    """A written form of a word: quiero is querer, "yo, present"."""

    __tablename__ = "dictionary_forms"
    __table_args__ = (by_beginning(__tablename__), SCHEMA)

    entry_id: Mapped[str] = mapped_column(ForeignKey(DictionaryEntry.id), primary_key=True)
    form: Mapped[str] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(primary_key=True)
    plain: Mapped[str]


class WordEntry(Base):
    """Which entry one of our vocabulary words is. Phrases have none."""

    __tablename__ = "word_entries"
    __table_args__ = SCHEMA

    word_id: Mapped[str] = mapped_column(ForeignKey(Word.id), primary_key=True)
    entry_id: Mapped[str] = mapped_column(ForeignKey(DictionaryEntry.id), primary_key=True, index=True)
