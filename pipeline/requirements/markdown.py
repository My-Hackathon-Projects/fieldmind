"""Read the rows of a Markdown table out of a document, and write one."""

import re
from collections.abc import Iterable, Sequence

SEPARATOR_CELL = "---"
CELL_BORDER = re.compile(r"(?<!\\)\|")
ESCAPED_PIPE = "\\|"
# A cell such as "<empty folder>" would otherwise be read as an HTML tag and not shown.
ESCAPED_ANGLE = "\\<"


def _cells(line: str) -> list[str]:
    inner = line.strip().removeprefix("|").removesuffix("|")
    return [cell.strip().replace(ESCAPED_PIPE, "|").replace(ESCAPED_ANGLE, "<")
            for cell in CELL_BORDER.split(inner)]


def table_rows(text: str, required: Iterable[str]) -> list[dict[str, str]]:
    """Rows of every table whose header has all the required columns, keyed by column name."""
    wanted = set(required)
    header: list[str] = []
    rows = []
    for line in text.splitlines():
        if not line.startswith("|"):
            header = []
            continue
        cells = _cells(line)
        if not header:
            header = cells if wanted <= set(cells) else []
        elif len(cells) == len(header) and not cells[0].startswith(SEPARATOR_CELL):
            rows.append(dict(zip(header, cells, strict=True)))
    return rows


def escape(text: str) -> str:
    return text.replace("|", ESCAPED_PIPE).replace("<", ESCAPED_ANGLE).replace("\n", " ")


def render_table(header: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    lines.extend("| " + " | ".join(escape(cell) for cell in row) + " |" for row in rows)
    return "\n".join(lines)
