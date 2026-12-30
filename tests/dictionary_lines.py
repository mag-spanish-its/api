"""Made-up lines of the kaikki.org file, for the tests of the dictionary."""

PRESENT = {"yo": "first-person singular", "tú": "second-person singular informal", "él": "third-person singular",
           "nosotros": "first-person plural", "vosotros": "second-person plural", "ellos": "third-person plural"}


def entry(word: str, pos: str, *senses: dict, forms: list = (), gender: str = "", ipa: str | None = None) -> dict:
    """A line of the kaikki.org file, with only what we read."""
    return {"word": word, "pos": pos, "lang_code": "es", "senses": list(senses), "forms": list(forms),
            "head_templates": [{"expansion": f"{word} {gender} (plural and so on)"}] if gender else [],
            "sounds": [{"rhymes": "-a"}, {"ipa": ipa}] if ipa else []}


def means(en: str, *tags: str, examples: list = ()) -> dict:
    return {"glosses": [en], "tags": list(tags), "examples": list(examples)}


def form_of(target: str, gloss: str, *tags: str) -> dict:
    return {"glosses": [gloss], "tags": ["form-of", *tags], "form_of": [{"word": target}]}


def form(text: str, tags: str) -> dict:
    return {"form": text, "tags": tags.split()}


def table(present: str, *more: dict, stem_change: str | None = None) -> list[dict]:
    """One conjugation, as Wiktionary has it after the main forms."""
    return [form("no-table-tags", "table-tags"), form("es-conj", "inflection-template"),
            *([form(f"{stem_change} alternation", "class")] if stem_change else []),
            *(form(text, f"indicative present {person}") for text, person in zip(present.split(), PRESENT.values())), *more]
