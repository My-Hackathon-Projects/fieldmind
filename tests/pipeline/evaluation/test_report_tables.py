import json

from pipeline.config import METRICS_FILE
from pipeline.evaluation.report_tables import render

SECTIONS = ("## Lift over the base model", "## activity, every method", "## problem, every method",
            "## Laptop against platform", "## Quantisation, shipped models", "## Teacher errors",
            "## Calibration of P(problem)", "## Contestants (same 400 rows)", "## Ablation",
            "## Hidden-problem check", "## Reproducibility",
            "## How the crews label kicks, stuck pipe, losses and overpull (training wells)",
            "## Aimed top-up selection on the validation slots")


def test_render_writes_every_section_of_the_committed_result() -> None:
    result = json.loads(METRICS_FILE.read_text())
    text = render(result)
    for heading in SECTIONS:
        assert heading in text
    assert f"Scored rows: {result['rows']['scored']}" in text
