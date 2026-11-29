"""The distil job descriptions and configs: accepted fields and the weekend settings."""

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
TASKS = ("activity", "problem")
JOB_FIELDS = {"task_description", "llm_as_a_judge_instructions",
              "synthetic_data_generation_instructions", "trace_processing_instructions"}
TEACHER = "zai.glm-5.3-low-thinking"
PARALLEL_REQUESTS = 32
LABELS_FILE = ROOT / "data" / "labels.json"
ACTIVITY_LABELS = 16


def job(task: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((ROOT / "distil" / task / "job_description.json").read_text())
    return data


def config(task: str) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((ROOT / "distil" / task / "config.yaml").read_text())
    return data


def described_labels(task: str) -> list[str]:
    lines = job(task)["task_description"].splitlines()
    return [line[2:].split(":")[0] for line in lines if line.startswith("- ")]


def mutator_labels(task: str) -> list[str]:
    values = config(task)["synthgen"]["mutators"][0]["values"]
    return [value.rsplit(" ", 1)[-1] for value in values]


@pytest.mark.parametrize("task", TASKS)
def test_job_description_has_only_platform_fields(task: str) -> None:
    assert set(job(task)) <= JOB_FIELDS
    assert job(task)["task_description"].endswith("Answer with the label only.")


@pytest.mark.parametrize("task", TASKS)
def test_config_uses_the_weekend_settings(task: str) -> None:
    cfg = config(task)
    assert cfg["base"]["task"] == "question-answering"
    assert cfg["base"]["teacher_model_name"] == TEACHER
    assert cfg["evaluation"]["llm_as_a_judge_model_name"] == TEACHER
    assert cfg["base"]["llm_num_parallel_requests"] == PARALLEL_REQUESTS
    assert cfg["synthgen"]["validation_instructions"]


def test_problem_labels_are_problem_and_ok() -> None:
    assert described_labels("problem") == ["problem", "ok"]
    assert {label.rstrip(",") for label in mutator_labels("problem")} == {"problem", "ok"}


def test_activity_mutators_cover_exactly_the_described_labels() -> None:
    described = described_labels("activity")
    assert len(described) == len(set(described)) == ACTIVITY_LABELS
    assert sorted(mutator_labels("activity")) == sorted(described)


@pytest.mark.skipif(not LABELS_FILE.exists(), reason="needs make data")
def test_activity_labels_match_the_prepared_label_list() -> None:
    labels = sorted(json.loads(LABELS_FILE.read_text())["labels"])
    assert sorted(described_labels("activity")) == labels


def test_aimed_generation_keeps_the_trained_prompt_and_judge() -> None:
    aimed = json.loads((ROOT / "distil" / "problem" / "aimed" / "job_description.json")
                       .read_text())
    assert set(aimed) <= JOB_FIELDS
    for field in ("task_description", "llm_as_a_judge_instructions"):
        assert aimed[field] == job("problem")[field]


def test_aimed_generation_config_differs_from_the_shipped_one_only_in_synthgen() -> None:
    aimed = yaml.safe_load((ROOT / "distil" / "problem" / "aimed" / "config.yaml").read_text())
    shipped = config("problem")
    assert {k: v for k, v in aimed.items() if k != "synthgen"} == {
        k: v for k, v in shipped.items() if k != "synthgen"}
    values = aimed["synthgen"]["mutators"][0]["values"]
    assert {value.rsplit(" ", 1)[-1] for value in values} == {"problem", "ok"}
