"""Run a test split through a local llama-server and score it, optionally against the
predictions distil made for the same rows (the parity check).

Run: python -m pipeline.local_eval --task problem (--model models/fm-problem-q8_0.gguf | --url URL)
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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

from pipeline.config import ROOT
from pipeline.distil_predictions import message_text, read_predictions
from pipeline.llama_server import running_server
from pipeline.metrics import scores

REQUEST_TIMEOUT_S = 60.0
CONCURRENCY = 4
PROBLEM_LABELS = ["problem", "ok"]
EVAL_PORT = 8099


@dataclass(frozen=True)
class Example:
    user: str
    gold: str


@dataclass(frozen=True)
class Prediction:
    label: str
    latency_ms: float


def grammar(labels: list[str]) -> str:
    """GBNF that only lets the model emit one of the labels."""
    return "root ::= " + " | ".join(f'"{label}"' for label in labels)


def request_body(system: str, user: str, labels: list[str],
                 temperature: float = 0.0) -> dict[str, Any]:
    longest = max(len(label) for label in labels)
    return {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature, "max_tokens": longest, "grammar": grammar(labels),
            "chat_template_kwargs": {"enable_thinking": False}}


def read_examples(path: Path) -> list[Example]:
    examples = []
    for line in path.read_text().splitlines():
        messages = json.loads(line)["messages"]
        user = next(m["content"] for m in messages if m["role"] == "user")
        examples.append(Example(user=user, gold=message_text(messages[-1])))
    return examples


async def classify(client: httpx.AsyncClient, url: str, body: dict[str, Any]) -> Prediction:
    start = time.perf_counter()
    response = await client.post(f"{url}/v1/chat/completions", json=body)
    response.raise_for_status()
    label = message_text(response.json()["choices"][0]["message"])
    return Prediction(label=label, latency_ms=(time.perf_counter() - start) * 1000)


async def run(examples: list[Example], url: str, system: str, labels: list[str], api_key: str,
              transport: httpx.AsyncBaseTransport | None = None,
              temperature: float = 0.0) -> list[Prediction]:
    limit = asyncio.Semaphore(CONCURRENCY)
    headers = {"Authorization": f"Bearer {api_key}"}
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S, headers=headers,
                                 transport=transport) as client:
        async def one(example: Example) -> Prediction:
            async with limit:
                body = request_body(system, example.user, labels, temperature)
                return await classify(client, url, body)
        return list(await asyncio.gather(*(one(e) for e in examples)))


def parity(local: list[str], platform: list[str]) -> float:
    """Share of rows where the local model gives the same label as the platform model."""
    if len(local) != len(platform):
        raise ValueError(f"row counts differ: local {len(local)}, platform {len(platform)}")
    return round(sum(a == b for a, b in zip(local, platform, strict=True)) / len(local), 4)


def summary(examples: list[Example], predictions: list[Prediction], positive: str | None,
            platform: list[str] | None) -> dict[str, Any]:
    labels = [p.label for p in predictions]
    latencies = sorted(p.latency_ms for p in predictions)
    result: dict[str, Any] = scores([e.gold for e in examples], labels, positive=positive)
    result["median_ms"] = round(statistics.median(latencies), 1)
    result["p95_ms"] = round(latencies[max(0, int(0.95 * len(latencies)) - 1)], 1)
    if platform is not None:
        result["parity"] = parity(labels, platform)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", choices=["activity", "problem"], required=True)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--url", help="a llama-server that is already running")
    target.add_argument("--model", type=Path, help="a GGUF file to serve for this run")
    parser.add_argument("--parity", type=Path, help="distil predictions on the same test split")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--temperature", type=float, default=0.0,
                        help="0 for the deployed classifier; 1.0 matches distil's sampling")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    task_dir = ROOT / "distil" / args.task
    system = json.loads((task_dir / "job_description.json").read_text())["task_description"]
    labels = (PROBLEM_LABELS if args.task == "problem"
              else json.loads((ROOT / "data" / "labels.json").read_text())["labels"])
    examples = read_examples(task_dir / "test.jsonl")
    key = os.environ.get("FM_LLM_KEY", "")
    if args.model:
        log = ROOT / "data" / f"llama-server-{args.model.stem}.log"
        with running_server(args.model, EVAL_PORT, key, log) as url:
            predictions = asyncio.run(run(examples, url, system, labels, key,
                                          temperature=args.temperature))
    else:
        predictions = asyncio.run(run(examples, args.url, system, labels, key,
                                      temperature=args.temperature))
    platform = read_predictions(args.parity)[1] if args.parity else None
    if args.out:
        args.out.write_text("".join(json.dumps({"gold": e.gold, "prediction": p.label}) + "\n"
                                    for e, p in zip(examples, predictions, strict=True)))
    positive = "problem" if args.task == "problem" else None
    print(json.dumps(summary(examples, predictions, positive, platform), indent=2))


if __name__ == "__main__":
    main()
