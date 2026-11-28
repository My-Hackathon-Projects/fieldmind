import pandas as pd

from pipeline.data.context import NO_EARLIER, add_model_inputs, model_input, previous_entries


def entries() -> pd.DataFrame:
    return pd.DataFrame({
        "doc": ["R1", "R1", "R2", "R1"],
        "comment": ["third", "first", "other report", "second"],
        "t_start": ["2010-01-01T08:00:00+00:00", "2010-01-01T06:00:00+00:00",
                    "2010-01-01T06:00:00+00:00", "2010-01-01T07:00:00+00:00"],
    })


def test_previous_entries_follow_time_within_each_report() -> None:
    prev = previous_entries(entries(), 2)
    assert list(prev["prev_1"]) == ["second", "", "", "first"]
    assert list(prev["prev_2"]) == ["first", "", "", ""]


def test_model_input_lists_earlier_entries_oldest_first() -> None:
    text = model_input("POOH to shoe", ["Circulated bottoms up", "Flow check, well static"])
    assert text == ("Earlier entries in this report:\n1. Circulated bottoms up\n"
                    "2. Flow check, well static\n\nEntry to classify:\nPOOH to shoe")


def test_model_input_without_history_says_none() -> None:
    assert f"report:\n{NO_EARLIER}\n" in model_input("RIH", ["", ""])


def test_add_model_inputs_keeps_row_order_and_report_boundaries() -> None:
    inputs = add_model_inputs(entries(), 2)
    assert inputs.iloc[0].endswith("1. first\n2. second\n\nEntry to classify:\nthird")
    assert inputs.iloc[2].endswith(f"report:\n{NO_EARLIER}\n\nEntry to classify:\nother report")
