from pathlib import Path

import pytest

from server.settings import ROOT, load_settings


def test_defaults_need_no_environment() -> None:
    settings = load_settings({})
    assert settings.activity_url == "http://127.0.0.1:8081"
    assert settings.problem_url == "http://127.0.0.1:8082"
    assert settings.answer_url == "http://127.0.0.1:8083"
    assert settings.base_url == "http://127.0.0.1:8084"
    assert settings.voice_backend == "local"
    assert settings.gradium_api_key == ""
    assert settings.max_audio_bytes == 5 * 1024 * 1024
    assert settings.voice_cloud_timeout_s == 8.0
    assert settings.activity_model == ROOT / "models" / "fm-activity-q8_0.gguf"


def test_a_token_is_generated_when_none_is_set() -> None:
    first, second = load_settings({}), load_settings({})
    assert len(first.token) >= 32
    assert first.token != second.token
    assert first.llm_key and first.llm_key != first.token


def test_environment_overrides_defaults(tmp_path: Path) -> None:
    settings = load_settings({
        "FM_TOKEN": "fixed-token", "FM_LLM_KEY": "llm", "FM_ACTIVITY_PORT": "9001",
        "FM_VOICE_BACKEND": "gradium", "GRADIUM_API_KEY": "k", "FM_DATA_DIR": str(tmp_path),
        "FM_HOST_IP": "192.168.8.10", "FM_VOICE_CLOUD_TIMEOUT_S": "2.5"})
    assert settings.token == "fixed-token"
    assert settings.llm_key == "llm"
    assert settings.activity_url == "http://127.0.0.1:9001"
    assert settings.voice_backend == "gradium"
    assert settings.chdb_path == tmp_path / "fieldmind.chdb"
    assert settings.host_ip == "192.168.8.10"
    assert settings.voice_cloud_timeout_s == 2.5


def test_an_unknown_voice_backend_is_rejected() -> None:
    with pytest.raises(ValueError, match="FM_VOICE_BACKEND"):
        load_settings({"FM_VOICE_BACKEND": "cloud"})


def test_a_non_numeric_port_names_the_variable() -> None:
    with pytest.raises(ValueError, match="FM_PROBLEM_PORT"):
        load_settings({"FM_PROBLEM_PORT": "eighty"})


@pytest.mark.parametrize("value", ["soon", "0", "-1", "nan", "inf"])
def test_a_cloud_timeout_that_is_not_a_positive_number_names_the_variable(value: str) -> None:
    with pytest.raises(ValueError, match="FM_VOICE_CLOUD_TIMEOUT_S"):
        load_settings({"FM_VOICE_CLOUD_TIMEOUT_S": value})
