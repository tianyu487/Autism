"""异常层级与环境变量读取。"""

import pytest

from autismcare.errors import (
    AutismCareError, ConfigError, GenerationError, MediaError, TTSError, env_float, env_int,
)


def test_message_and_hint_are_kept_apart():
    error = AutismCareError("出错了", hint="这样修")
    assert str(error) == "出错了" and error.hint == "这样修"


def test_hint_is_optional():
    assert AutismCareError("出错了").hint == ""


@pytest.mark.parametrize("cls", [GenerationError, TTSError, MediaError])
def test_service_errors_remain_runtime_errors_for_existing_callers(cls):
    assert issubclass(cls, RuntimeError) and issubclass(cls, AutismCareError) and cls.exit_code == 1


def test_config_error_has_its_own_exit_code_and_is_not_a_runtime_error():
    assert ConfigError.exit_code == 2 and not issubclass(ConfigError, RuntimeError)


def test_tts_errors_are_retryable_unless_stated():
    assert TTSError("x").retryable is True and TTSError("x", retryable=False).retryable is False


class TestEnvInt:
    def test_unset_gives_the_default(self):
        assert env_int("AUTISMCARE_TEST_UNSET", 7) == 7

    @pytest.mark.parametrize("raw, expected", [("5", 5), (" 12 ", 12), ("-3", -3)])
    def test_valid_values(self, monkeypatch, raw, expected):
        monkeypatch.setenv("AUTISMCARE_TEST_INT", raw)
        assert env_int("AUTISMCARE_TEST_INT", 7) == expected

    @pytest.mark.parametrize("raw", ["", "abc", "1.5"])
    def test_garbage_gives_the_default_instead_of_crashing(self, monkeypatch, raw):
        monkeypatch.setenv("AUTISMCARE_TEST_INT", raw)
        assert env_int("AUTISMCARE_TEST_INT", 7) == 7

    def test_minimum_is_enforced(self, monkeypatch):
        monkeypatch.setenv("AUTISMCARE_TEST_INT", "0")
        assert env_int("AUTISMCARE_TEST_INT", 7, minimum=1) == 1


class TestEnvFloat:
    def test_unset_gives_the_default(self):
        assert env_float("AUTISMCARE_TEST_UNSET") is None and env_float("AUTISMCARE_TEST_UNSET", 2.5) == 2.5

    def test_valid_and_invalid(self, monkeypatch):
        monkeypatch.setenv("AUTISMCARE_TEST_FLOAT", "30.5")
        assert env_float("AUTISMCARE_TEST_FLOAT") == 30.5
        monkeypatch.setenv("AUTISMCARE_TEST_FLOAT", "soon")
        assert env_float("AUTISMCARE_TEST_FLOAT", 1.0) == 1.0
