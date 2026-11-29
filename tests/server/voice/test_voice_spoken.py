import pytest

from pipeline.config import GLOSSARY_FILE
from server.prompts import read_glossary
from server.voice.spoken import NOT_IN_GLOSSARY, spoken


@pytest.mark.parametrize(("text", "said"), [
    ('the 13 3/8" shoe', "the thirteen and three eighths inch shoe"),
    ('M/U 8 1/2" BHA', "make up eight and a half inch bottom hole assembly"),
    ("set 9 5/8 inch casing", "set nine and five eighths inch casing"),
    ("drilled 12 1/4 inch hole", "drilled twelve and a quarter inch hole"),
    ("ran 13-3/8\" casing", "ran thirteen and three eighths inch casing"),
    ('a 3/4" valve', "a three quarters inch valve"),
    ("1/2 inch line", "a half inch line"),
    ("26 15/16 inch", "twenty-six and fifteen sixteenths inch"),
    ("RIH on 5 1/2 DP", "run in hole on five and a half DP"),
])
def test_inch_sizes_and_fractions_are_read_as_words(text: str, said: str) -> None:
    assert spoken(text) == said


@pytest.mark.parametrize(("text", "said"), [
    ("1.50 sg", "1 point five zero specific gravity"),
    ("ECD 1.41 SG", "equivalent circulating density 1 point four one specific gravity"),
    ("from 2,927 m", "from 2927 metres"),
    ("2,000.5 m", "2000 point five metres"),
    ("1,234,567 t", "1234567 tonnes"),
    ("heave 9.7 m.", "heave 9 point seven metres."),
])
def test_numbers_drop_thousands_separators_and_say_decimals_digit_by_digit(
        text: str, said: str) -> None:
    assert spoken(text) == said


@pytest.mark.parametrize(("text", "said"), [
    ("2450 m MD", "2450 metres measured depth"),
    ("2450mMD", "2450 metres measured depth"),
    ("20 m per hour", "20 metres per hour"),
    ("43 m3 of mud", "43 cubic metres of mud"),
    ("42 - 40 m3/hr", "42 to 40 cubic metres per hour"),
    ("ROP 3-18 m/h", "ROP 3 to 18 metres per hour"),
    ("at 2250 l/min", "at 2250 litres per minute"),
    ("at 2250 L/MIN", "at 2250 litres per minute"),
    ("at 2200 LPM", "at 2200 litres per minute"),
    ("at 1,800 lpm", "at 1800 litres per minute"),
    ("300 t on the hook", "300 tonnes on the hook"),
    ("300 T on the hook", "300 tonnes on the hook"),
    ("60 MT overpull", "60 tonnes overpull"),
    ("15t", "15 tonnes"),
    ("torque 16-27 kNm", "torque 16 to 27 kilonewton metres"),
    ("180 bar", "180 bar"),
    ("1300lpm/83bar", "1300 litres per minute/83 bar"),
    ("tested to 20/345 bar for 5/10 min", "tested to 20 and 345 bar for 5 and 10 min"),
])
def test_units_after_a_number_and_ranges_are_spoken(text: str, said: str) -> None:
    assert spoken(text) == said


@pytest.mark.parametrize(("text", "said"), [
    ("POOH to shoe", "pull out of hole to shoe"),
    ("POH to shoe", "pull out of hole to shoe"),
    ("RIH w/ BHA", "run in hole with bottom hole assembly"),
    ("Circ B/U", "circulate bottoms up"),
    ("WOB 15 t", "weight on bit 15 tonnes"),
    ("WOW, cranes down", "waiting on weather, cranes down"),
    ("tagged TOC", "tagged top of cement"),
    ("P/U, L/D, R/B, R/U, R/D, B/O, L/O",
     "pick up, lay down, rack back, rig up, rig down, break out, lay out"),
])
def test_glossary_shorthand_is_said_the_way_a_driller_says_it(text: str, said: str) -> None:
    assert spoken(text) == said


@pytest.mark.parametrize("text", [
    "Pumped 5 min, mud and tea, the team met at the rig.",
    "Wind 25 m/s from the north.",
    "On NO 15/9-19 B and NO 15/9-F-1 on 2013-08-23.",
    "Logged on 15.11.1997 at 1st and 2nd connection.",
    "circulation, BHAs, POOHED, mt. Everest, MDT tool",
    "",
])
def test_text_without_shorthand_is_left_alone(text: str) -> None:
    assert spoken(text) == text


def test_shorthand_kept_outside_the_glossary_is_not_in_the_glossary() -> None:
    names = {name.casefold() for term in read_glossary(GLOSSARY_FILE)
             for name in (term.term, *term.aliases)}
    assert names.isdisjoint(name.casefold() for name in NOT_IN_GLOSSARY)
