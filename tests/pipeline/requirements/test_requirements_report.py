from collections.abc import Callable
from pathlib import Path

from pipeline.requirements.markdown import render_table, table_rows
from pipeline.requirements.model import Context, Entry, Requirement, Result, Status
from pipeline.requirements.registry import REQUIREMENTS
from pipeline.requirements.report import console, counts, evaluate, failed, markdown

MakeContext = Callable[..., Context]


def fixed(status: Status, how: str = "done") -> Callable[[Context], Result]:
    def check(ctx: Context) -> Result:
        return Result(status, how, ("README.md", "make test"))

    return check


ENTRIES = [Entry(Requirement("A-1", "guide", "Pass me"), fixed(Status.PASS)),
           Entry(Requirement("A-2", "guide", "Look at me"), fixed(Status.MANUAL, "a | b"))]


def test_registry_ids_are_unique_and_every_entry_has_a_source() -> None:
    ids = [entry.requirement.id for entry in REQUIREMENTS]

    assert len(ids) == len(set(ids))
    assert all(entry.requirement.source and entry.requirement.text for entry in REQUIREMENTS)


def test_console_and_counts(tmp_path: Path, make_ctx: MakeContext) -> None:
    rows = evaluate(ENTRIES, make_ctx(tmp_path))

    assert counts(rows) == "1 PASS, 0 FAIL, 1 MANUAL, 0 SKIP"
    assert "A-1  PASS    Pass me: done" in console(rows)
    assert not failed(rows)


def test_any_fail_fails_the_run(tmp_path: Path, make_ctx: MakeContext) -> None:
    entries = [*ENTRIES, Entry(Requirement("A-3", "guide", "Fail"), fixed(Status.FAIL))]

    assert failed(evaluate(entries, make_ctx(tmp_path)))


def test_markdown_table_reads_back_with_escaped_pipes(tmp_path: Path,
                                                     make_ctx: MakeContext) -> None:
    document = markdown(evaluate(ENTRIES, make_ctx(tmp_path)))

    rows = table_rows(document, ("Requirement", "Status"))
    assert [row["Status"] for row in rows] == ["**PASS**", "**MANUAL**"]
    assert "a \\| b" in document
    assert rows[1]["How we meet it"] == "a | b"
    assert "README.md, make test" in document
    assert "`" not in document


def test_markdown_keeps_angle_brackets_as_text(tmp_path: Path, make_ctx: MakeContext) -> None:
    entries = [Entry(Requirement("A-4", "guide", "Rebuild"),
                     fixed(Status.PASS, "rebuilt in <empty folder>"))]

    document = markdown(evaluate(entries, make_ctx(tmp_path)))

    assert "rebuilt in \\<empty folder>" in document
    assert table_rows(document, ("How we meet it",))[0]["How we meet it"] == (
        "rebuilt in <empty folder>")


def test_table_rows_skip_other_tables_and_the_separator() -> None:
    text = ("| x | y |\n| --- | --- |\n| 1 | 2 |\n\n"
            + render_table(("Id", "Cost $"), [("m1", "1.35"), ("m2", "0")]))

    assert table_rows(text, ("Id", "Cost $")) == [{"Id": "m1", "Cost $": "1.35"},
                                                  {"Id": "m2", "Cost $": "0"}]
