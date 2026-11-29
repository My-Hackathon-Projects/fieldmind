from pathlib import Path

import pytest

from server.settings import MIN_SECRET_CHARS, ROOT, load_settings

FIXED_TOKEN = "fixed-pairing-token-0123456789abcdef"
FIXED_LLM_KEY = "fixed-model-server-key-0123456789ab"


def test_defaults_need_no_environment() -> None:
    settings = load_settings({})
    assert settings.activity_url == "http://127.0.0.1:8081"
    assert settings.problem_url == "http://127.0.0.1:8082"
    assert settings.answer_url == "http://127.0.0.1:8083"
    assert settings.base_url == "http://127.0.0.1:8084"
    assert settings.voice_backend == "local"
    assert settings.voice == "Preston"
    assert settings.gradium_api_key == ""
    assert settings.max_audio_bytes == 5 * 1024 * 1024
    assert settings.voice_cloud_timeout_s == 8.0
    assert settings.activity_model == ROOT / "models" / "fm-activity-q8_0.gguf"


def test_a_token_is_generated_when_none_is_set() -> None:
    first, second = load_settings({}), load_settings({})
    assert len(first.token) >= 32
    assert first.token != second.token
    assert first.llm_key
    assert first.llm_key != first.token


def test_environment_overrides_defaults(tmp_path: Path) -> None:
    settings = load_settings({
        "FM_TOKEN": FIXED_TOKEN, "FM_LLM_KEY": FIXED_LLM_KEY, "FM_ACTIVITY_PORT": "9001",
        "FM_VOICE_BACKEND": "gradium", "GRADIUM_API_KEY": "k", "FM_DATA_DIR": str(tmp_path),
        "FM_HOST_IP": "192.168.8.10", "FM_VOICE_CLOUD_TIMEOUT_S": "2.5"})
    assert settings.token == FIXED_TOKEN
    assert settings.llm_key == FIXED_LLM_KEY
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


@pytest.mark.parametrize("name", ["FM_VOICE_CLOUD_TIMEOUT_S", "FM_BODY_READ_S"])
@pytest.mark.parametrize("value", ["soon", "0", "-1", "nan", "inf"])
def test_a_time_limit_that_is_not_a_positive_number_names_the_variable(name: str,
                                                                        value: str) -> None:
    with pytest.raises(ValueError, match=name):
        load_settings({name: value})


def test_request_limits_default_to_a_json_cap_a_rate_and_a_slow_request_count() -> None:
    settings = load_settings({})
    assert settings.max_json_bytes == 64 * 1024
    assert settings.rate_limit_requests == 30
    assert settings.rate_limit_window_s == 10.0
    assert settings.max_slow_requests == 2
    assert settings.body_read_s == 15.0


def test_the_rate_limit_can_be_raised_for_load_tests() -> None:
    settings = load_settings({"FM_RATE_LIMIT_REQUESTS": "600", "FM_RATE_LIMIT_WINDOW_S": "60"})
    assert settings.rate_limit_requests == 600
    assert settings.rate_limit_window_s == 60.0


@pytest.mark.parametrize("value", ["many", "0", "-3", "2.5"])
def test_a_rate_limit_that_is_not_a_positive_count_names_the_variable(value: str) -> None:
    with pytest.raises(ValueError, match="FM_RATE_LIMIT_REQUESTS"):
        load_settings({"FM_RATE_LIMIT_REQUESTS": value})


@pytest.mark.parametrize("name", ["FM_TOKEN", "FM_LLM_KEY"])
def test_a_short_secret_is_refused_without_echoing_it(name: str) -> None:
    too_short = "q" * (MIN_SECRET_CHARS - 1)
    with pytest.raises(ValueError, match=f"{name} must be at least 32 characters") as raised:
        load_settings({name: too_short})
    assert too_short not in str(raised.value)
    assert "secrets.token_urlsafe(32)" in str(raised.value)


@pytest.mark.parametrize("name", ["FM_TOKEN", "FM_LLM_KEY"])
def test_a_secret_of_32_characters_loads(name: str) -> None:
    secret = "s" * 32
    settings = load_settings({name: secret})
    assert secret in (settings.token, settings.llm_key)
