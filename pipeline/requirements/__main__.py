"""Check every requirement, print the table, write docs/requirements.md; exit 1 on any FAIL."""

import os
import sys
from pathlib import Path

from pipeline.config import ROOT
from pipeline.requirements.model import default_context
from pipeline.requirements.offline import RESULT_ENV
from pipeline.requirements.registry import REQUIREMENTS
from pipeline.requirements.report import console, evaluate, failed, markdown

DOC = ROOT / "docs" / "requirements.md"


def main() -> int:
    result_file = os.environ.get(RESULT_ENV)
    ctx = default_context(ROOT, Path(result_file) if result_file else None)
    rows = evaluate(REQUIREMENTS, ctx)
    print(console(rows))
    DOC.write_text(markdown(rows))
    print(f"wrote {DOC.relative_to(ROOT)}")
    return 1 if failed(rows) else 0


if __name__ == "__main__":
    sys.exit(main())
