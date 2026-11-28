from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
TASKS = ("activity", "problem")


@dataclass(frozen=True)
class PrepareConfig:
    raw_dir: Path = DATA_DIR / "raw" / "volve_ddr" / "data"
    data_dir: Path = DATA_DIR
    distil_dir: Path = ROOT / "distil"
    min_comment_chars: int = 8
    max_entry_hours: float = 24.0
    test_fraction: float = 0.10
    top_k_codes: int = 15
    min_test_rows_per_label: int = 20
    activity_seeds_per_label: int = 40
    problem_seeds_per_label: int = 100
    # None: every training row, in its natural mix.
    activity_real_rows_per_label: int | None = None
    problem_real_rows_per_label: int | None = None
    distil_test_rows: int = 400
    seed: int = 7
    context_entries: int = 2
