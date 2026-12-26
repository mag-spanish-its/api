import unicodedata

import pytest

from app.checking.check_answer import Issue, check_gap

LONG = ["Mi hermano no bebe café, solo bebe té."]


@pytest.mark.parametrize("typed", ["soy", " Soy ", "SOY.", "¡soy!"])
def test_capitals_spaces_and_punctuation_do_not_matter(typed):
    result = check_gap(typed, ["soy"])
    assert (result.verdict, result.issues) == ("right", ())


def test_any_accepted_answer_is_right():
    assert check_gap("no tengo", ["no lo tengo", "no tengo"]).expected == "no tengo"


def test_something_else_is_wrong_and_shows_the_expected_answer():
    result = check_gap("eres", ["soy"])
    assert (result.verdict, result.issues, result.expected) == ("wrong", (), "soy")


@pytest.mark.parametrize("typed", ["", "   ", "?"])
def test_an_empty_answer_is_wrong(typed):
    assert check_gap(typed, ["soy"]).verdict == "wrong"
    assert check_gap(typed, LONG).verdict == "wrong"


@pytest.mark.parametrize(("typed", "expected", "issue"), [
    ("ingles", "inglés", Issue("accent", "ingles", "inglés")),
    ("éres", "eres", Issue("accent", "éres", "eres")),
    ("tu", "tú", Issue("accent", "tu", "tú")),
    ("manana", "mañana", Issue("enye", "manana", "mañana")),
    ("Cómo te llamas?", "¿Cómo te llamas?", Issue("opening_mark", "Cómo", "¿Cómo")),
])
def test_small_mistakes_are_right_but_pointed_out(typed, expected, issue):
    result = check_gap(typed, [expected])
    assert (result.verdict, result.issues) == ("right", (issue,))


def test_every_small_mistake_is_listed():
    result = check_gap("Como se llama la nina alemana?", ["¿Cómo se llama la niña alemana?"])
    assert result.verdict == "right"
    assert [issue.kind for issue in result.issues] == ["opening_mark", "accent", "enye"]


def test_the_accepted_answer_with_the_fewest_issues_is_used():
    result = check_gap("esta", ["está", "esta"])
    assert (result.expected, result.issues) == ("esta", ())


def test_an_accent_typed_as_two_characters_is_the_same():
    assert check_gap(unicodedata.normalize("NFD", "mañana en París"), ["mañana en París"]).issues == ()


def test_only_n_for_enye_is_a_small_mistake():
    assert check_gap("maño", ["mano"]).verdict == "wrong"


def test_a_long_answer_that_does_not_match_is_unsure():
    assert check_gap("Mi hermano solo bebe té, no café.", LONG).verdict == "unsure"
    assert check_gap("mi hermano no bebe café solo bebe té", LONG).verdict == "right"


def test_picking_the_wrong_choice_is_wrong():
    long_choices = ["leo un libro en el sofá.", "salgo a correr con mi perro."]
    assert check_gap(long_choices[1], long_choices[:1], long_choices).verdict == "wrong"
    assert check_gap("tu", ["tú"], ["tu", "tú"]).verdict == "wrong"  # here the accent is the question
    assert check_gap("tú", ["tú"], ["tu", "tú"]).verdict == "right"


def test_the_result_names_the_checker_that_made_it():
    assert check_gap("soy", ["soy"]).checker == "check-1"
