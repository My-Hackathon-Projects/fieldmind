from pipeline.data.relevance import (
    HAPPENED_ENTRIES,
    NOT_RELEVANT,
    NOTHING_LOGGED,
    RELEVANT,
    label,
    pair_text,
)


def test_the_pair_reads_entry_earlier_entries_then_the_incident() -> None:
    text = pair_text("Top drive failed.", ["Drilled to 2000 m."], ["TDS fault."], ["Changed PLC."])

    assert text == ("New entry, flagged by the crew:\nTop drive failed.\n\n"
                    "Earlier entries in its report:\n1. Drilled to 2000 m.\n\n"
                    "Past incident, what happened:\n1. TDS fault.\n\n"
                    "Past incident, what its report logged next:\n1. Changed PLC.")


def test_missing_earlier_and_next_entries_are_said_in_words() -> None:
    text = pair_text("Losses.", [], ["Lost returns."], [])

    assert "Earlier entries in its report:\nnone\n" in text
    assert text.endswith(f"what its report logged next:\n{NOTHING_LOGGED}")


def test_a_long_event_is_cut_to_its_first_entries() -> None:
    happened = [f"step {n}" for n in range(HAPPENED_ENTRIES + 2)]

    text = pair_text("Stuck.", [], happened, [])

    assert f"{HAPPENED_ENTRIES}. step {HAPPENED_ENTRIES - 1}" in text
    assert f"step {HAPPENED_ENTRIES}" not in text


def test_the_label_names_the_verdict() -> None:
    assert (label(relevant=True), label(relevant=False)) == (RELEVANT, NOT_RELEVANT)
