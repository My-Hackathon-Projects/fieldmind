"""Every setting the server reads, from the environment or .env, with defaults that run offline.

Variables (all optional):
  FM_TOKEN          pairing token the phone sends; a random one is generated when unset
  FM_LLM_KEY        API key between the API and the local llama-servers; random when unset
                    (a set FM_TOKEN or FM_LLM_KEY must be at least 32 characters long)
  FM_ACTIVITY_PORT, FM_PROBLEM_PORT, FM_ANSWER_PORT, FM_BASE_PORT   model server ports
  FM_HOST_IP        laptop address shown in the pairing banner; the LAN address when unset
  FM_PORT           HTTPS port of the API
  FM_DATA_DIR       folder with activities.parquet and the chDB store
  FM_WHISPER_MODEL  faster-whisper model name; FM_VOICE  Phonon voice name
  FM_VOICE_BACKEND  local (default, offline) or gradium (cloud, needs GRADIUM_API_KEY)
  FM_VOICE_CLOUD_TIMEOUT_S  seconds before a Gradium call gives up and the local backend answers
  FM_RATE_LIMIT_REQUESTS, FM_RATE_LIMIT_WINDOW_S  requests each client may make to /api/* per
                    window (default 30 per 10 s); raise them for load tests such as a latency run
  FM_BODY_READ_S    seconds a client has to send a whole /api/* request body (default 15, enough
                    for the 5 MiB recording limit on a slow Wi-Fi); past it the request gets 408
  FM_MAX_FIELD_ENTRIES  entries /api/classify and /api/entries may log in the store, all
                    wellbores counted together (default 10000, about half a year at 50 a day);
                    past it the request gets 507
Field entries live in the chDB store next to the reports; `make db` rebuilds the store without
them.
Set a fixed FM_TOKEN for a demo: without it every restart makes a new token and the phone has to
pair again. Set FM_HOST_IP to the laptop's address on the router: the banner shows it, and
`make serve` and `make run` bind to it. HOST (a make variable, for example `make serve
HOST=192.168.8.10`) overrides the bind address; without HOST or FM_HOST_IP, both `make run` and
`make serve` bind to 127.0.0.1, so the API is reachable on the LAN only when one of them is set.
Model downloads use HF_HOME; make serve and make e2e set HF_HUB_OFFLINE=1 so nothing is fetched
from the network at run time.
"""

import math
import os
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
MODEL_HOST = "127.0.0.1"
TOKEN_BYTES = 32
# A hand-picked secret shorter than this is easy to guess; token_urlsafe(TOKEN_BYTES) gives 43.
MIN_SECRET_CHARS = 32
RANDOM_STRING_COMMAND = (
    f'python3 -c "import secrets; print(secrets.token_urlsafe({TOKEN_BYTES}))"')
VOICE_BACKENDS = ("local", "gradium")
# Travis, the Ask voice, is a man: a steady, low-set Phonon voice that carries through a phone.
TRAVIS_VOICE = "Preston"
KIBIBYTE = 1024
MEBIBYTE = 1024 * KIBIBYTE


@dataclass(frozen=True)
class Settings:
    token: str
    llm_key: str
    activity_url: str
    problem_url: str
    answer_url: str
    base_url: str
    models_dir: Path
    activity_model: Path
    problem_model: Path
    answer_model: Path
    base_model: Path
    host_ip: str
    port: int
    data_dir: Path
    chdb_path: Path
    web_dir: Path
    certs_dir: Path
    logs_dir: Path
    whisper_model: str
    whisper_compute: str
    voice: str
    voice_backend: str
    gradium_api_key: str
    voice_cloud_timeout_s: float
    rate_limit_requests: int
    rate_limit_window_s: float
    body_read_s: float
    max_field_entries: int
    max_audio_bytes: int = 5 * MEBIBYTE
    # The phone stops recording at 60 s (MAX_RECORDING_MS in web/js/recorder.js); a small upload
    # can decode to hours of samples, so decoding stops past this length.
    max_audio_s: float = 120.0
    # The largest valid request the app sends, an entry and two earlier entries of 2,000
    # characters at up to 4 UTF-8 bytes each, is under 25 KB.
    max_json_bytes: int = 64 * KIBIBYTE
    max_slow_requests: int = 2
    max_entry_chars: int = 2000
    max_question_chars: int = 500
    max_tts_chars: int = 1200
    model_timeout_s: float = 30.0
    answer_timeout_s: float = 60.0


def _port(env: Mapping[str, str], name: str, default: int) -> int:
    value = env.get(name, str(default))
    if not value.isdigit():
        raise ValueError(f"{name} must be a port number, got {value!r}")
    return int(value)


def _count(env: Mapping[str, str], name: str, default: int) -> int:
    value = env.get(name, str(default))
    if not (value.isdigit() and int(value) > 0):
        raise ValueError(f"{name} must be a positive whole number, got {value!r}")
    return int(value)


def _seconds(env: Mapping[str, str], name: str, default: float) -> float:
    value = env.get(name, str(default))
    try:
        seconds = float(value)
    except ValueError as err:
        raise ValueError(f"{name} must be a number of seconds, got {value!r}") from err
    if not (math.isfinite(seconds) and seconds > 0):
        raise ValueError(f"{name} must be a positive number of seconds, got {value!r}")
    return seconds


def _secret(env: Mapping[str, str], name: str) -> str:
    """The configured secret, or a random one when unset; a short one is refused unechoed."""
    value = env.get(name)
    if not value:
        return secrets.token_urlsafe(TOKEN_BYTES)
    if len(value) < MIN_SECRET_CHARS:
        raise ValueError(f"{name} must be at least {MIN_SECRET_CHARS} characters long; make one "
                         f"with {RANDOM_STRING_COMMAND}")
    return value


def load_settings(env: Mapping[str, str]) -> Settings:
    voice_backend = env.get("FM_VOICE_BACKEND", "local")
    if voice_backend not in VOICE_BACKENDS:
        raise ValueError(f"FM_VOICE_BACKEND must be one of {VOICE_BACKENDS}, got {voice_backend!r}")
    data_dir = Path(env.get("FM_DATA_DIR", str(ROOT / "data")))
    models = ROOT / "models"

    def url(name: str, default: int) -> str:
        return f"http://{MODEL_HOST}:{_port(env, name, default)}"

    return Settings(
        token=_secret(env, "FM_TOKEN"),
        llm_key=_secret(env, "FM_LLM_KEY"),
        activity_url=url("FM_ACTIVITY_PORT", 8081),
        problem_url=url("FM_PROBLEM_PORT", 8082),
        answer_url=url("FM_ANSWER_PORT", 8083),
        base_url=url("FM_BASE_PORT", 8084),
        models_dir=models,
        activity_model=models / "fm-activity-q8_0.gguf",
        problem_model=models / "fm-problem-q8_0.gguf",
        answer_model=models / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
        base_model=models / "Qwen3-0.6B-Q8_0.gguf",
        host_ip=env.get("FM_HOST_IP", ""),
        port=_port(env, "FM_PORT", 8443),
        data_dir=data_dir,
        chdb_path=data_dir / "fieldmind.chdb",
        web_dir=ROOT / "web",
        certs_dir=ROOT / "certs",
        logs_dir=ROOT / "logs",
        whisper_model=env.get("FM_WHISPER_MODEL", "small.en"),
        whisper_compute="int8",
        voice=env.get("FM_VOICE", TRAVIS_VOICE),
        voice_backend=voice_backend,
        gradium_api_key=env.get("GRADIUM_API_KEY", ""),
        voice_cloud_timeout_s=_seconds(env, "FM_VOICE_CLOUD_TIMEOUT_S", 8.0),
        rate_limit_requests=_count(env, "FM_RATE_LIMIT_REQUESTS", 30),
        rate_limit_window_s=_seconds(env, "FM_RATE_LIMIT_WINDOW_S", 10.0),
        body_read_s=_seconds(env, "FM_BODY_READ_S", 15.0),
        max_field_entries=_count(env, "FM_MAX_FIELD_ENTRIES", 10000),
    )


def _environment() -> dict[str, str]:
    file_values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    return {**file_values, **os.environ}


settings = load_settings(_environment())
