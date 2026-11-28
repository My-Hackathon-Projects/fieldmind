"""Every setting the server reads, from the environment or .env, with defaults that run offline.

Variables (all optional):
  FM_TOKEN          pairing token the phone sends; a random one is generated when unset
  FM_LLM_KEY        API key between the API and the local llama-servers; random when unset
  FM_ACTIVITY_PORT, FM_PROBLEM_PORT, FM_ANSWER_PORT, FM_BASE_PORT   model server ports
  FM_HOST_IP        laptop address shown in the pairing banner; the LAN address when unset
  FM_PORT           HTTPS port of the API
  FM_DATA_DIR       folder with activities.parquet and the chDB store
  FM_WHISPER_MODEL  faster-whisper model name; FM_VOICE  Phonon voice name
  FM_VOICE_BACKEND  local (default, offline) or gradium (cloud, needs GRADIUM_API_KEY)
  FM_VOICE_CLOUD_TIMEOUT_S  seconds before a Gradium call gives up and the local backend answers
Model downloads use HF_HOME; set HF_HUB_OFFLINE=1 at run time (tools/offline.sh) so nothing is
fetched from the network.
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
VOICE_BACKENDS = ("local", "gradium")
MEBIBYTE = 1024 * 1024


@dataclass(frozen=True)
class Settings:
    token: str
    llm_key: str
    activity_url: str
    problem_url: str
    answer_url: str
    base_url: str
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
    max_audio_bytes: int = 5 * MEBIBYTE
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


def _seconds(env: Mapping[str, str], name: str, default: float) -> float:
    value = env.get(name, str(default))
    try:
        seconds = float(value)
    except ValueError as err:
        raise ValueError(f"{name} must be a number of seconds, got {value!r}") from err
    if not (math.isfinite(seconds) and seconds > 0):
        raise ValueError(f"{name} must be a positive number of seconds, got {value!r}")
    return seconds


def load_settings(env: Mapping[str, str]) -> Settings:
    voice_backend = env.get("FM_VOICE_BACKEND", "local")
    if voice_backend not in VOICE_BACKENDS:
        raise ValueError(f"FM_VOICE_BACKEND must be one of {VOICE_BACKENDS}, got {voice_backend!r}")
    data_dir = Path(env.get("FM_DATA_DIR", str(ROOT / "data")))
    models = ROOT / "models"

    def url(name: str, default: int) -> str:
        return f"http://{MODEL_HOST}:{_port(env, name, default)}"

    return Settings(
        token=env.get("FM_TOKEN") or secrets.token_urlsafe(TOKEN_BYTES),
        llm_key=env.get("FM_LLM_KEY") or secrets.token_urlsafe(TOKEN_BYTES),
        activity_url=url("FM_ACTIVITY_PORT", 8081),
        problem_url=url("FM_PROBLEM_PORT", 8082),
        answer_url=url("FM_ANSWER_PORT", 8083),
        base_url=url("FM_BASE_PORT", 8084),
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
        voice=env.get("FM_VOICE", "Everly"),
        voice_backend=voice_backend,
        gradium_api_key=env.get("GRADIUM_API_KEY", ""),
        voice_cloud_timeout_s=_seconds(env, "FM_VOICE_CLOUD_TIMEOUT_S", 8.0),
    )


def _environment() -> dict[str, str]:
    file_values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    return {**file_values, **os.environ}


settings = load_settings(_environment())
