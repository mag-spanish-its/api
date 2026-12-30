"""Loads the Spanish words of Wiktionary into the dictionary tables, instead of what is there.

The file is made by kaikki.org: https://kaikki.org/dictionary/Spanish/index.html (CC BY-SA). Each line is one word as one
part of speech, or one written form of a word. domain/dictionary.md in the its_app repo says why it is read like this.

    python -m app.domain.load_dictionary /kaikki/kaikki.org-dictionary-Spanish.jsonl
"""

import asyncio
import json
import re
import sys
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Base, owner_engine
from app.domain.dictionary import GRAMMAR, DictionaryEntry, DictionaryForm, WordEntry, bare, is_variant, one_by_one, plain
from app.domain.tables import Word

OLD = {"obsolete", "archaic", "dated", "rare"}
HIDDEN = {"vulgar", "offensive", "slur", "derogatory"} | OLD
NOT_A_MEANING = "Used other than"  # ... figuratively or idiomatically: see campo, de
EXAMPLES = 3  # for one meaning
STEPS = 3  # guapísima -> guapísimo -> guapo

PERSONS = ["first-person", "second-person", "third-person"]
WHO = ["yo", "tú", "él, ella, usted", "nosotros", "vosotros", "ellos, ellas, ustedes"]
COMMANDED = {1: "tú", 2: "usted", 3: "nosotros", 4: "vosotros", 5: "ustedes"}  # by the place in WHO
VOS = {"vos-form", "voseo", "with-voseo"}
TENSES = {  # Wiktionary's words for it, our name for the table, and what learners read
    ("present", "subjunctive"): ("present_subjunctive", "present subjunctive"),
    ("imperfect", "subjunctive"): ("imperfect_subjunctive", "past subjunctive"),
    ("future", "subjunctive"): (None, "future subjunctive"),  # nobody uses it any more
    ("conditional",): ("conditional", "conditional"),
    ("future",): ("future", "future"),
    ("preterite",): ("preterite", "past (indefinido)"),
    ("imperfect",): ("imperfect", "past (imperfecto)"),
    ("present",): ("present", "present"),
}


def read_dictionary(lines: Iterable[str | bytes]) -> tuple[list[dict], list[dict]]:
    """The rows for the entries and for the forms."""
    entries: list[dict] = []
    ids: dict[tuple[str, str], list[str]] = defaultdict(list)  # by word and part of speech
    links: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)  # the same, to another word with a label
    for line in lines:
        source = json.loads(line)
        word, pos = key = source["word"], source["pos"]
        heading = source["head_templates"][0].get("expansion", "") if source.get("head_templates") else ""
        meanings = []
        for sense in source["senses"]:
            if targets := sense.get("form_of") or sense.get("alt_of"):
                label = describe_form(pos, sense["glosses"][-1], sense.get("tags", [])) if sense.get("glosses") else pos
                links[key] += [(target["word"].split(" combined with ")[0], label) for target in targets]
            elif sense.get("glosses"):
                meanings.append(read_meaning(sense, heading))
        if meanings:
            number = len(ids[key]) + 1
            ids[key].append(f"{word}-{pos}" + (f"-{number}" if number > 1 else ""))
            entries.append({"id": ids[key][-1], "word": word, "plain": plain(word), "pos": pos, "gender": read_gender(pos, heading.removeprefix(word)),
                            "ipa": next((sound["ipa"] for sound in source.get("sounds", []) if "ipa" in sound), None),
                            "meanings": meanings, "inflection": read_inflection(pos, source.get("forms", [])),
                            "english": list(dict.fromkeys(
                                part for meaning in meanings if not meaning["hidden"] and not meaning["en"].startswith(NOT_A_MEANING)
                                for part in one_by_one(meaning["en"])))})

    parts_of_speech = defaultdict(list)
    for word, pos in [*ids, *links]:
        parts_of_speech[word].append(pos)

    def follow(key: tuple[str, str], labels: list[str], steps: int = STEPS) -> Iterable[tuple[str, str]]:
        """The entries that a form belongs to, through other forms when those have no meaning of their own."""
        for target, label in links.get(key, []):
            found = labels if labels and key[1] == "verb" else [*labels, label]  # feminine + superlative, but only: yo, present
            same = (target, key[1])
            others = [(target, pos) for pos in parts_of_speech.get(target, [])]
            for next_key in [same] if same in ids or same in links else others:
                if next_key in ids:
                    yield from ((entry_id, ", ".join(found)) for entry_id in ids[next_key])
                elif steps > 1:  # words can point at each other
                    yield from follow(next_key, found, steps - 1)

    forms = dict.fromkeys((entry_id, word, label) for word, pos in links for entry_id, label in follow((word, pos), []))
    return entries, [{"entry_id": entry_id, "form": form, "label": label, "plain": plain(form)} for entry_id, form, label in forms]


def read_meaning(sense: dict, heading: str) -> dict:
    said = " ".join(sense.get("raw_glosses", []))
    # fin m or (archaic) f: only the gender is old, but Wiktionary marks every meaning
    tags = [tag for tag in sense.get("tags", []) if not (tag in OLD and f"({tag})" in heading and tag not in said)]
    examples = [example for example in sense.get("examples", []) if example.get("text") and example.get("translation")]
    examples.sort(key=lambda example: example.get("type") != "example")  # the others are quotations, often long and old
    return {"en": sense["glosses"][-1], "labels": [tag for tag in tags if tag not in ("masculine", "feminine")],
            "hidden": not HIDDEN.isdisjoint(tags),
            "examples": [{"es": example["text"], "en": example["translation"]} for example in examples[:EXAMPLES]]}


def read_gender(pos: str, heading: str) -> str | None:
    """heading, without the word itself: m (plural actores)"""
    if pos not in ("noun", "name"):
        return None
    shown = heading.split("(")[0].split()
    return " or ".join(name for letter, name in (("m", "masculine"), ("f", "feminine")) if letter in shown) or None


def read_inflection(pos: str, forms: list[dict]) -> dict:
    """The forms to show in a table. Two ways to say the same are in one text: jerséis / jerseys"""
    found: dict = {}

    def add(name: str, form: str, place: int | None = None, places: int = 6) -> None:
        if form in ("-", ""):
            return
        cells = found.setdefault(name, [None] * places) if place is not None else found
        key = place if place is not None else name
        known = cells[key] if place is not None else found.get(name)
        if known is None or form not in known.split(" / "):
            cells[key] = f"{known} / {form}" if known else form

    if pos != "verb":
        names = {("plural",): "plural", ("feminine",): "feminine", ("masculine", "plural"): "masculine_plural",
                 ("feminine", "plural"): "feminine_plural", ("feminine", "masculine", "plural"): "plural"}
        for form in forms:
            if name := names.get(tuple(sorted(form.get("tags", [])))):
                add(name, form["form"])
        return found

    starts = [place for place, form in enumerate(forms) if "inflection-template" in form.get("tags", [])]
    if not starts:
        return found
    end = starts[1] if len(starts) > 1 else len(forms)  # later tables are the reflexive forms or another conjugation
    for form in forms[starts[0] + 1:end]:
        text_, tags = form["form"], set(form.get("tags", []))
        who = persons(tags)
        if "class" in tags:
            change = text_.removesuffix(" alternation").replace("-", " → ")
            if change not in found.setdefault("stem_change", []):
                found["stem_change"].append(change)
        elif tags & (VOS | {"negative", "combined-form", "table-tags"}):
            continue
        elif "participle" in tags:
            if "feminine" not in tags and "plural" not in tags:
                add("participle", text_)
        elif "gerund" in tags:
            if not who:
                add("gerund", text_)
        elif "imperative" in tags:
            for person in who:
                if person in COMMANDED:
                    add("command", text_, list(COMMANDED).index(person), len(COMMANDED))
        elif tense := tense_of(tags):
            for person in who:
                if tense[0]:
                    add(tense[0], text_, person)
    return found


def persons(words: set[str]) -> list[int]:
    """Places in WHO."""
    return [number + (3 if "plural" in words else 0) for number, person in enumerate(PERSONS) if person in words]


def tense_of(words: set[str]) -> tuple[str | None, str] | None:
    return next((names for needed, names in TENSES.items() if words.issuperset(needed)), None)


def describe_form(pos: str, gloss: str, tags: list[str]) -> str:
    """What a learner reads about a form. gloss: second-person singular imperative of dar combined with me"""
    grammar, _, combined = gloss.partition(" combined with ")
    words = set(re.split(r"[ /]", grammar.split(" of ")[0]))
    words |= {f"{word}-person" for word in words & {"first", "second", "third"}}
    if pos != "verb":
        return describe_other(words) or describe_other(set(tags)) or gloss

    words |= set(tags)
    if "le/les" in combined and "direct object" in combined.partition(" and ")[2]:
        combined = combined.replace("le/les", "se")  # le + lo = se lo
    pronouns = re.findall(r"\b(?:me|te|se|nos|os|los?|las?|les?)\b", combined.split(";")[0])
    if "participle" in words:
        label = ", ".join(filter(None, ["past participle", describe_other(words)]))
    elif "gerund" in words or "infinitive" in words:
        label = "gerund" if "gerund" in words else "infinitive"
    else:
        who = persons(words)
        imperative = "imperative" in words
        names = ["vos"] if words & VOS else [COMMANDED.get(person, WHO[person]) if imperative else WHO[person] for person in who]
        tense = "command" if imperative else (tense_of(words) or (None, None))[1]
        if not names or not tense:
            return gloss
        label = f"{' / '.join(names)}, {tense}"
    return " + ".join([label, *pronouns])


def describe_other(words: set[str]) -> str:
    degree = [word for word in ("superlative", "comparative", "diminutive", "augmentative") if word in words]
    gender = [word for word in ("masculine", "feminine") if word in words and (word == "feminine" or "plural" in words)]
    return ", ".join(filter(None, [" ".join(gender + ["plural"] * ("plural" in words)), *degree]))


async def load_dictionary(session: AsyncSession, lines: Iterable[str | bytes]) -> dict[str, int]:
    """Replace the whole dictionary and return how many rows each table got. The caller commits."""
    entries, forms = read_dictionary(lines)
    await session.execute(text("TRUNCATE domain.word_entries, domain.dictionary_forms, domain.dictionary_entries"))
    for entry in entries:
        entry |= {name: json.dumps(entry[name], ensure_ascii=False) for name in ("meanings", "inflection")}
    await copy(session, DictionaryEntry, entries)
    await copy(session, DictionaryForm, forms)
    await session.execute(text("ANALYZE domain.dictionary_entries, domain.dictionary_forms"))  # or searching is slow at first
    return {DictionaryEntry.__tablename__: len(entries), DictionaryForm.__tablename__: len(forms),
            WordEntry.__tablename__: await link_words(session)}


async def copy(session: AsyncSession, table: type[Base], rows: list[dict]) -> None:
    """Much faster than INSERT for this many rows."""
    columns = table.__table__.columns.keys()
    connection = await (await session.connection()).get_raw_connection()
    await connection.driver_connection.copy_records_to_table(
        table.__tablename__, schema_name="domain", columns=columns, records=(tuple(row[name] for name in columns) for row in rows))


async def link_words(session: AsyncSession) -> int:
    """Find the entry of every word of our vocabulary. Needed after loading the dictionary or the vocabulary."""
    await session.execute(delete(WordEntry))
    ours = {id: (*read_word(es, en), en) for id, es, en in await session.execute(select(Word.id, Word.es, Word.en).where(Word.active))}
    texts = {text_ for word, *_ in ours.values() for text_ in (word, word.lower())}
    columns = (DictionaryEntry.id, DictionaryEntry.pos, DictionaryEntry.gender, DictionaryEntry.meanings)
    entries, forms, unlikely = defaultdict(list), defaultdict(list), defaultdict(list)
    for word, is_visible, *entry in await session.execute(
        select(DictionaryEntry.word, func.cardinality(DictionaryEntry.english) > 0, *columns)
        .where(DictionaryEntry.word.in_(texts)).order_by(DictionaryEntry.id)
    ):
        (entries if is_visible else unlikely)[word].append(entry)  # huevos: eggs before the vulgar word
    for form, label, *entry in await session.execute(
        select(DictionaryForm.form, DictionaryForm.label, *columns).join(DictionaryEntry, DictionaryForm.entry_id == DictionaryEntry.id)
        .where(DictionaryForm.form.in_(texts)).order_by(DictionaryEntry.id)
    ):
        (unlikely if is_variant(label) else forms)[form].append(entry)

    rows = []
    for word_id, (word, pos, gender, en) in ours.items():
        small = word.lower()  # we write some nouns with a capital letter: Este = east, Ciencias = the school subject
        found = (choose(entries[word], forms[word], pos, gender, en)
                 or choose(entries[small], forms[small], pos or "noun", gender, en)
                 or choose(unlikely[word], [], pos, gender, en))
        rows += [{"word_id": word_id, "entry_id": entry_id} for entry_id in found]
    if rows:
        await session.execute(insert(WordEntry), rows)
    return len(rows)


def read_word(es: str, en: str) -> tuple[str, str | None, str | None]:
    """The word itself, and its part of speech and gender if we can tell: la mesa -> mesa, noun, feminine"""
    article = re.match(r"(el/la|los/las|el|la|los|las) ", es)
    word = bare(es).lower() if es.startswith("¡") else bare(es)
    gender = {"el": "masculine", "los": "masculine", "la": "feminine", "las": "feminine"}.get(article[1]) if article else None
    return word, "noun" if article else "verb" if en.startswith("to ") else None, gender


def choose(entries: list, forms: list, pos: str | None, gender: str | None, en: str) -> list[str]:
    """Which entries a word of ours is: those spelled like it, or else those it is a form of.

    With a known part of speech the one that fits best. Otherwise it is no noun or verb, so every grammar word, adjective and
    number, or whatever else there is. Of entries with the same part of speech only the one that means what our word means."""
    entries, forms = (sorted(found, key=lambda entry: -likeness(en, entry[3])) for found in (entries, forms))
    if pos:
        fitting = [(gender is not None and gender not in (its_gender or ""), place, id)
                   for place, (id, its_pos, its_gender, _) in enumerate([*entries, *forms]) if its_pos == pos]
        own = [option for option in fitting if option[1] < len(entries)]
        return [min(own or fitting)[2]] if fitting else []
    likely = (*GRAMMAR, "adj", "num", "name", "phrase")
    options = [{its_pos: id for id, its_pos, *_ in reversed(found) if (its_pos in likely) is wanted and (wanted or its_pos not in excluded)}
               for wanted, excluded in ((True, ()), (False, ("noun", "verb")), (False, ())) for found in (entries, forms)]
    return list(dict.fromkeys(next(filter(None, options), {}).values()))


def likeness(en: str, meanings: list[dict]) -> int:
    """How many words our translation shares with a meaning: "German (language)" fits the language better than the person."""
    def words(text_: str) -> set[str]:
        return set(re.findall(r"[a-z]+", text_.lower())) - {"a", "an", "the", "to", "of", "or", "in", "and"}

    def shared(word: str, others: set[str]) -> int:
        similar = any(min(len(word), len(other)) >= 4 and (word.startswith(other) or other.startswith(word)) for other in others)
        return 2 if word in others else int(similar)  # sailing and sail

    return max((sum(shared(word, words(meaning["en"])) for word in words(en)) for meaning in meanings if not meaning["hidden"]), default=0)


async def main(path: Path) -> None:
    engine = owner_engine()
    async with AsyncSession(engine) as session, session.begin():  # all or nothing
        with path.open("rb") as lines:
            counts = await load_dictionary(session, lines)
    await engine.dispose()
    print(f"Loaded {path.name}: " + ", ".join(f"{count} {table}" for table, count in counts.items()))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m app.domain.load_dictionary <JSONL file of kaikki.org>")
    asyncio.run(main(Path(sys.argv[1])))
