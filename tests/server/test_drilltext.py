import pytest

from server.drilltext import sizes, tokens


@pytest.mark.parametrize(("text", "token"), [
    ('Drilled 17 1/2" hole', "17.5in"), ("RIH with 17-1/2'' BHA", "17.5in"),
    ("RIH with 8½ BHA", "8.5in"), ('9,5" drift', "9.5in"), ('36" conductor', "36in"),
    ("13 3/8 casing shoe", "13.375in"),
])
def test_a_size_in_any_spelling_is_one_token(text: str, token: str) -> None:
    assert token in tokens(text)


@pytest.mark.parametrize("text", ["NO 15/9-F-14", "Drilled to 2054 m", "1,55 SG mud"])
def test_wellbore_names_depths_and_densities_are_not_sizes(text: str) -> None:
    assert sizes(text) == set()


@pytest.mark.parametrize(("crew", "spelled"), [
    ("POOH to 1200 m", "pulled out of hole to 1200 m"),
    ("POH", "pulling out of the hole"),
    ("RIH", "ran in hole"),
    ("TDS brake fault", "top drive brake fault"),
    ("WOW", "waited on weather"),
    ("losses", "lost circulation"),
    ("csg", "casing"),
    ("Attempted, no success", "Attempted without sucess"),
])
def test_crew_shorthand_and_spelled_out_forms_share_tokens(crew: str, spelled: str) -> None:
    assert sorted(tokens(crew)) == sorted(tokens(spelled))


def test_question_words_are_dropped_and_words_are_stemmed() -> None:
    assert tokens("When did the pumps fail and how were they repaired?") == [
        "pump", "fail", "repair"]
    assert tokens("What fixed the losses?") == ["losses"]
