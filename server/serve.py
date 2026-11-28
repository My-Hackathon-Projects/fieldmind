"""Start the model servers, wait until they are healthy, then serve the HTTPS API.

Run: python -m server.serve [--eval] [--host HOST]
--eval also starts the base model. Ctrl+C or SIGTERM stops the API and every model server.
Each model server logs to <logs_dir>/<name>.log.
"""

import argparse
import ipaddress
import logging
import os
import signal
from dataclasses import dataclass
from pathlib import Path
from types import FrameType
from urllib.parse import urlsplit

import uvicorn

from pipeline.inference.llama_server import ServerSpec, running_servers
from server.settings import Settings, settings

APP = "server.app:app"
LOCALHOST = "localhost"
DEFAULT_HOST = "127.0.0.1"
KEY_FILE = "key.pem"
CERT_FILE = "cert.pem"
SIGNAL_EXIT_BASE = 128
ANSWER_DOWNLOAD = ("hf download unsloth/Qwen3-4B-Instruct-2507-GGUF"
                   " Qwen3-4B-Instruct-2507-Q4_K_M.gguf --local-dir models/")
BASE_DOWNLOAD = 'hf download ggml-org/Qwen3-0.6B-GGUF --include "*Q8_0*" --local-dir models/'

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelServer:
    name: str
    model: Path
    url: str
    how_to_get: str


def model_servers(config: Settings, with_base: bool) -> list[ModelServer]:
    servers = [
        ModelServer("activity", config.activity_model, config.activity_url,
                    "make gguf TASK=activity SLM=<slm-id>"),
        ModelServer("problem", config.problem_model, config.problem_url,
                    "make gguf TASK=problem SLM=<slm-id>"),
        ModelServer("answer", config.answer_model, config.answer_url, ANSWER_DOWNLOAD),
    ]
    if with_base:
        servers.append(ModelServer("base", config.base_model, config.base_url, BASE_DOWNLOAD))
    return servers


def missing_files(servers: list[ModelServer], config: Settings) -> list[str]:
    problems = [f"{s.name} model not found: {s.model}; get it with: {s.how_to_get}"
                for s in servers if not s.model.is_file()]
    for tls_file in (config.certs_dir / KEY_FILE, config.certs_dir / CERT_FILE):
        if not tls_file.is_file():
            problems.append(f"TLS file not found: {tls_file}; create it with mkcert (README)")
    return problems


def port_of(url: str) -> int:
    port = urlsplit(url).port
    if port is None:
        raise ValueError(f"model server URL has no port: {url}")
    return port


def loopback_warning(host: str) -> str | None:
    """Why a phone cannot pair when the API listens only on this laptop, else None."""
    try:
        loopback = host == LOCALHOST or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return None
    if not loopback:
        return None
    return (f"the API listens on {host} only, so no phone can reach it; set FM_HOST_IP in .env "
            "to the laptop's Wi-Fi address (or run make serve HOST=<address>) to pair a phone")


def run_api(config: Settings, host: str) -> None:
    uvicorn.run(APP, host=host, port=config.port, workers=1,
                ssl_keyfile=str(config.certs_dir / KEY_FILE),
                ssl_certfile=str(config.certs_dir / CERT_FILE))


def serve(config: Settings, with_base: bool, host: str) -> None:
    servers = model_servers(config, with_base)
    problems = missing_files(servers, config)
    if problems:
        raise SystemExit("cannot start FieldMind:\n" + "\n".join(problems))
    config.logs_dir.mkdir(parents=True, exist_ok=True)
    # uvicorn imports the app in this process, so it reuses these values; the export keeps any
    # later load_settings(os.environ) on the same key and token.
    os.environ["FM_TOKEN"] = config.token
    os.environ["FM_LLM_KEY"] = config.llm_key
    specs = [ServerSpec(s.model, port_of(s.url), config.logs_dir / f"{s.name}.log")
             for s in servers]
    with running_servers(specs, config.llm_key):
        log.info("model servers ready: %s; logs in %s",
                 ", ".join(f"{s.name} {s.url}" for s in servers), config.logs_dir)
        if warning := loopback_warning(host):
            log.warning(warning)
        run_api(config, host)


def _exit_on_signal(signum: int, _frame: FrameType | None) -> None:
    raise SystemExit(SIGNAL_EXIT_BASE + signum)


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the model servers and the HTTPS API.")
    parser.add_argument("--eval", action="store_true", help="also start the base model")
    parser.add_argument("--host", default=DEFAULT_HOST, help="address the HTTPS API binds to")
    args = parser.parse_args()
    logging.basicConfig(format="%(levelname)s: %(message)s")
    log.setLevel(logging.INFO)
    # uvicorn re-raises the signal it caught once it has shut down. SIGTERM's default action
    # would end the process before the model servers are stopped; SystemExit unwinds instead.
    for stop_signal in (signal.SIGINT, signal.SIGTERM):
        signal.signal(stop_signal, _exit_on_signal)
    serve(settings, args.eval, args.host)


if __name__ == "__main__":
    main()
