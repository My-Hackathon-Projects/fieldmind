from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
GLOSSARY_FILE = CONFIG_DIR / "glossary.json"
SAFETY_TERMS_FILE = CONFIG_DIR / "safety_terms.json"
THRESHOLD_FILE = CONFIG_DIR / "problem_threshold.json"
DATA_DIR = ROOT / "data"
DISTIL_DIR = ROOT / "distil"
MODELS_DIR = ROOT / "models"
RESULTS_DIR = ROOT / "results"
ACTIVITIES_NAME = "activities.parquet"
LABELS_NAME = "labels.json"
ACTIVITIES_FILE = DATA_DIR / ACTIVITIES_NAME
LABELS_FILE = DATA_DIR / LABELS_NAME
MIXES_DIR = DATA_DIR / "mixes"
METRICS_FILE = RESULTS_DIR / "metrics.json"
HIDDEN_PROBLEMS_FILE = RESULTS_DIR / "hidden-problems.json"
TASKS = ("activity", "problem")
# The column of data/activities.parquet that holds each task's label.
TARGET_COLUMN = {"activity": "label", "problem": "problem"}


@dataclass(frozen=True)
class PrepareConfig:
    raw_dir: Path = DATA_DIR / "raw" / "volve_ddr" / "data"
    data_dir: Path = DATA_DIR
    distil_dir: Path = DISTIL_DIR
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
