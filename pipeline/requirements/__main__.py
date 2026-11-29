"""Check every requirement, print the table, write docs/REQUIREMENTS.md; exit 1 on any FAIL."""

import sys

from pipeline.config import ROOT
from pipeline.requirements.model import default_context
from pipeline.requirements.registry import REQUIREMENTS
from pipeline.requirements.report import console, evaluate, failed, markdown
from pipeline.requirements.rules import GENERATED_DOC

DOC = ROOT / GENERATED_DOC


def main() -> int:
    rows = evaluate(REQUIREMENTS, default_context(ROOT))
    print(console(rows))
    DOC.write_text(markdown(rows))
    print(f"wrote {DOC.relative_to(ROOT)}")
    return 1 if failed(rows) else 0


if __name__ == "__main__":
    sys.exit(main())
