"""Run a test split through a local llama-server and score it, optionally against the
predictions distil made for the same rows (the parity check).

Run: python -m pipeline.evaluation.local_eval --task problem
         (--model models/fm-problem-q8_0.gguf | --url URL)
         [--parity distil_predictions.jsonl] [--out local_predictions.jsonl]
With --model a llama-server is started on localhost for the run and stopped afterwards; with --url
the server must already run with --jinja and the API key from .env.
"""

import argparse
import asyncio
import json
import os
import statistics
import time
from collections.abc import Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

from pipeline.config import DATA_DIR, DISTIL_DIR, LABELS_FILE, ROOT, TASKS
from pipeline.data.distil_export import Row, read_rows
from pipeline.data.labels import PROBLEM, PROBLEM_LABELS
from pipeline.evaluation.metrics import DECIMALS, scores
from pipeline.evaluation.scored_rows import agreement
from pipeline.evaluation.sources import read_predictions, scored_rows_file
from pipeline.inference.chat import CHAT_PATH, reply_text, request_body
from pipeline.inference.llama_server import running_server

REQUEST_TIMEOUT_S = 60.0
CONCURRENCY = 4
EVAL_PORT = 8099
P95 = 0.95


@dataclass(frozen=True)
class Prediction:
    label: str
    latency_ms: float


@dataclass(frozen=True)
class TaskPrompt:
    """The system prompt a task was trained with and the labels its answer must be one of."""

    system: str
    labels: tuple[str, ...]


@dataclass(frozen=True)
class Endpoint:
    """A llama-server's base URL and API key; transport replaces the network in tests."""

    url: str
    api_key: str
    transport: httpx.AsyncBaseTransport | None = None


def task_prompt(task: str) -> TaskPrompt:
    system = json.loads((DISTIL_DIR / task / "job_description.json").read_text())
    labels = (PROBLEM_LABELS if task == PROBLEM
              else tuple(json.loads(LABELS_FILE.read_text())["labels"]))
    return TaskPrompt(system=system["task_description"], labels=labels)


def client(endpoint: Endpoint) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S, transport=endpoint.transport,
                             headers={"Authorization": f"Bearer {endpoint.api_key}"})


async def classify(http: httpx.AsyncClient, url: str, body: dict[str, Any]) -> Prediction:
    start = time.perf_counter()
    response = await http.post(f"{url}{CHAT_PATH}", json=body)
    response.raise_for_status()
    label = reply_text(response.json())
    return Prediction(label=label, latency_ms=(time.perf_counter() - start) * 1000)


async def run(examples: Sequence[Row], endpoint: Endpoint, prompt: TaskPrompt, *,
              temperature: float = 0.0, concurrency: int = CONCURRENCY) -> list[Prediction]:
    limit = asyncio.Semaphore(concurrency)
    async with client(endpoint) as http:
        async def one(example: Row) -> Prediction:
            async with limit:
                body = request_body(prompt.system, example.user, prompt.labels, temperature)
                return await classify(http, endpoint.url, body)

        return list(await asyncio.gather(*(one(e) for e in examples)))


def latency_ms(latencies: Sequence[float]) -> dict[str, float]:
    """Median and nearest-rank 95th percentile of per-request times."""
    ordered = sorted(latencies)
    return {"median": float(statistics.median(ordered)),
            "p95": ordered[max(0, int(P95 * len(ordered)) - 1)]}


def summary(examples: Sequence[Row], predictions: Sequence[Prediction], positive: str | None,
            platform: Sequence[str] | None) -> dict[str, Any]:
    labels = [p.label for p in predictions]
    latency = latency_ms([p.latency_ms for p in predictions])
    result: dict[str, Any] = scores([e.answer for e in examples], labels, positive=positive)
    result["median_ms"] = round(latency["median"], 1)
    result["p95_ms"] = round(latency["p95"], 1)
    if platform is not None:
        result["parity"] = round(agreement(labels, platform), DECIMALS)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", choices=TASKS, required=True)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--url", help="a llama-server that is already running")
    target.add_argument("--model", type=Path, help="a GGUF file to serve for this run")
    parser.add_argument("--parity", type=Path, help="distil predictions on the same test split")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--temperature", type=float, default=0.0,
                        help="0 for the deployed classifier; 1.0 matches distil's sampling")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    examples = read_rows(scored_rows_file(args.task))
    key = os.environ.get("FM_LLM_KEY", "")
    server = (running_server(args.model, EVAL_PORT, key,
                             DATA_DIR / f"llama-server-{args.model.stem}.log")
              if args.model else nullcontext(args.url))
    with server as url:
        predictions = asyncio.run(run(examples, Endpoint(url, key), task_prompt(args.task),
                                      temperature=args.temperature))
    platform = read_predictions(args.parity).predictions if args.parity else None
    if args.out:
        args.out.write_text("".join(json.dumps({"gold": e.answer, "prediction": p.label}) + "\n"
                                    for e, p in zip(examples, predictions, strict=True)))
    positive = PROBLEM if args.task == PROBLEM else None
    print(json.dumps(summary(examples, predictions, positive, platform), indent=2))


if __name__ == "__main__":
    main()
