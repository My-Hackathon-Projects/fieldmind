import math

import pytest

from server.question import DEPTH_TOLERANCE_M, parse_question

WELLBORES = ["NO 15/9-19 A", "NO 15/9-19 B", "NO 15/9-19 BT2", "NO 15/9-F-1", "NO 15/9-F-1 A",
             "NO 15/9-F-1 C", "NO 15/9-F-14", "NO 15/9-F-15", "NO 15/9-F-15 A"]


@pytest.mark.parametrize("named", ["F-14", "F14", "f-14", "15/9-F-14", "NO 15/9-F-14",
                                   "15/9 F 14"])
def test_a_wellbore_is_recognised_in_its_usual_forms(named: str) -> None:
    assert parse_question(f"What went wrong on {named}?", WELLBORES).wellbores == (
        "NO 15/9-F-14",)


@pytest.mark.parametrize(("question", "expected"), [
    ("Problems on F-1 C in 2014", ("NO 15/9-F-1 C",)),
    ("Problems on F-1", ("NO 15/9-F-1", "NO 15/9-F-1 A", "NO 15/9-F-1 C")),
    ("Losses on 15/9-19 B", ("NO 15/9-19 B",)),
    ("Stuck on 15/9-19 BT2", ("NO 15/9-19 BT2",)),
    ("Compare F-14 and F-15 A", ("NO 15/9-F-14", "NO 15/9-F-15 A")),
    ("What happened on F-1 before the move?", ("NO 15/9-F-1", "NO 15/9-F-1 A",
                                               "NO 15/9-F-1 C")),
])
def test_the_longest_name_wins_and_a_bare_well_includes_its_sidetracks(
        question: str, expected: tuple[str, ...]) -> None:
    assert parse_question(question, WELLBORES).wellbores == expected


@pytest.mark.parametrize("question", ["What happened on 19 B?", "What happened on F-99?",
                                      "When did we lose circulation before?",
                                      "Was F-15a ever drilled"])
def test_names_off_the_allow_list_or_without_the_block_are_not_filters(question: str) -> None:
    assert parse_question(question, WELLBORES).wellbores == ()


def test_the_ranking_text_leaves_out_the_wellbore_and_the_date() -> None:
    question = parse_question("When did we lose circulation on 15/9-19 B in November 1997?",
                              WELLBORES)
    assert question.text == "When did we lose circulation on in ?"
    assert question.question.endswith("November 1997?")


@pytest.mark.parametrize(("question", "inches"), [
    ('Losses in the 36" hole', 36.0),
    ('Problems drilling the 26" section', 26.0),
    ('Mud pump shut down while drilling the 17 1/2" hole', 17.5),
    ('Anything in the 17-1/2" section?', 17.5),
    ("Stuck in the 12 1/4 hole", 12.25),
    ("Losses in the 8½ hole", 8.5),
    ('Losses in the 8.5" hole', 8.5),
    ('Losses in the 8 1/2 inch hole', 8.5),
])
def test_a_hole_section_is_read_from_the_size_before_hole_or_section(question: str,
                                                                     inches: float) -> None:
    assert parse_question(question, WELLBORES).section_in == inches


@pytest.mark.parametrize("question", ['Flex stab stuck in the 13 3/8" shoe',
                                      'Why could the 9.5" drift not enter the casing?'])
def test_a_size_that_is_not_a_hole_section_is_no_section_filter(question: str) -> None:
    assert parse_question(question, WELLBORES).section_in is None


@pytest.mark.parametrize(("question", "depth"), [
    ("What happened at 3191 m?", (3191 - DEPTH_TOLERANCE_M, 3191 + DEPTH_TOLERANCE_M)),
    ("Losses at 2950m", (2950 - DEPTH_TOLERANCE_M, 2950 + DEPTH_TOLERANCE_M)),
    ("Losses between 2000 and 2500 m",
     (2000 - DEPTH_TOLERANCE_M, 2500 + DEPTH_TOLERANCE_M)),
    ("Tight hole from 3600 m to 3400 m",
     (3400 - DEPTH_TOLERANCE_M, 3600 + DEPTH_TOLERANCE_M)),
    ("Losses below 3000 m", (3000.0, math.inf)),
    ("Shallow gas above 500 m", (0.0, 500.0)),
])
def test_a_depth_or_depth_range_is_read_in_metres(question: str,
                                                  depth: tuple[float, float]) -> None:
    assert parse_question(question, WELLBORES).depth_m == depth


@pytest.mark.parametrize("question", ["How much mud was lost, 43 m3?",
                                      "Cranes down for wind above 40 knots",
                                      "Was it 5 m behind the bit?"])
def test_volumes_speeds_and_short_lengths_are_not_depths(question: str) -> None:
    assert parse_question(question, WELLBORES).depth_m is None


@pytest.mark.parametrize(("question", "dates"), [
    ("What was repaired on the top drive in August 1997?", ("1997-08-01", "1997-08-31")),
    ("What failed in Feb 2014?", ("2014-02-01", "2014-02-28")),
    ("What happened on 21 September 2008?", ("2008-09-21", "2008-09-21")),
    ("Who was the supervisor on F-1 C in 2014?", ("2014-01-01", "2014-12-31")),
    ("Losses between 2007 and 2009", ("2007-01-01", "2009-12-31")),
])
def test_a_year_month_or_day_becomes_a_date_range(question: str,
                                                  dates: tuple[str, str]) -> None:
    assert parse_question(question, WELLBORES).dates == dates


@pytest.mark.parametrize("question", ["Pumped 2020 lpm at 2014 m", "Pressure 2010 bar",
                                      "What happened at 3191 m?"])
def test_numbers_with_units_are_not_years(question: str) -> None:
    assert parse_question(question, WELLBORES).dates is None


@pytest.mark.parametrize(("question", "types"), [
    ("When did we lose circulation before?", ("circulation loss", "mud loss")),
    ("How much mud was lost?", ("mud loss",)),
    ("When did the string get stuck and how was it freed?", ("stuck equipment",)),
    ("What happened when the hole packed off?", ("stuck equipment",)),
    ("What failures did we have on the iron roughneck?",
     ("equipment failure", "operation failed")),
    ("Why could the diverter not land?", ("operation failed",)),
    ("Why did the crew land the diverter?", ()),
    ("Was there an incident involving a service hand?", ("injury",)),
])
def test_the_crews_problem_types_are_read_from_the_question(question: str,
                                                            types: tuple[str, ...]) -> None:
    assert parse_question(question, WELLBORES).problem_types == types


def test_a_question_about_what_went_wrong_wants_problem_entries() -> None:
    assert parse_question("What went wrong while pulling out of hole?", WELLBORES).wants_problem
    assert not parse_question("What wind speeds did we wait on weather for?",
                              WELLBORES).wants_problem
