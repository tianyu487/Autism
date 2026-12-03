"""测试公共设施。

原则:单元测试**不联网、不等待、不依赖密钥**。
- 所有 urllib 请求默认被拦截(需要的测试自己换成假的 urlopen);
- time.sleep 被替换成记录器(重试退避不真的等);
- 与外部服务相关的环境变量被清空,插画后端默认关闭;
- Claude 用一个假的 `anthropic` 模块代替(见 fake_anthropic)。
"""

from __future__ import annotations

import sys
import time
import types
import urllib.request
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

_ENV_TO_CLEAR = [
    "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
    "AUTISMCARE_MODEL", "AUTISMCARE_API_RETRIES", "AUTISMCARE_API_TIMEOUT",
    "AUTISMCARE_TTS", "AUTISMCARE_TTS_RETRIES", "AUTISMCARE_ZH_VOICE", "AUTISMCARE_EN_VOICE",
    "AUTISMCARE_AZURE_STYLE", "AZURE_SPEECH_KEY", "AZURE_SPEECH_REGION",
    "AUTISMCARE_IMAGE_RETRIES", "AUTISMCARE_DEBUG",
]


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch):
    """每个测试都从干净的环境变量开始;插画默认关闭(不请求图像服务)。"""
    for name in _ENV_TO_CLEAR:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AUTISMCARE_IMAGE", "none")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """拦截 urllib:任何没被显式打桩的网络请求都让测试立刻失败。"""
    def _blocked(*args, **kwargs):
        raise AssertionError("测试里不允许真实联网;请给 urllib.request.urlopen 打桩。")
    monkeypatch.setattr(urllib.request, "urlopen", _blocked)


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    """把 time.sleep 换成记录器,返回记录到的秒数列表(用于断言退避策略)。"""
    recorded: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: recorded.append(s))
    return recorded


# ---------------------------------------------------------------------------
# 假的 anthropic SDK:异常层级与真实 SDK 一致,但不联网
# ---------------------------------------------------------------------------
class FakeBlock:
    def __init__(self, type_: str, text: str = ""):
        self.type = type_
        self.text = text


class FakeResponse:
    def __init__(self, text: str | None = None, *, stop_reason: str = "end_turn",
                 with_thinking: bool = False):
        self.stop_reason = stop_reason
        self.content = []
        if with_thinking:
            self.content.append(FakeBlock("thinking"))
        if text is not None:
            self.content.append(FakeBlock("text", text))


def _build_fake_anthropic() -> types.ModuleType:
    mod = types.ModuleType("anthropic")

    class AnthropicError(Exception):
        pass

    class APIError(AnthropicError):
        pass

    class APIConnectionError(APIError):
        pass

    class APITimeoutError(APIConnectionError):
        pass

    class APIStatusError(APIError):
        status_code = 500

        def __init__(self, message: str = "", status_code: int | None = None):
            super().__init__(message)
            if status_code is not None:
                self.status_code = status_code

    def _status(name: str, code: int):
        return type(name, (APIStatusError,), {"status_code": code})

    mod.AnthropicError = AnthropicError
    mod.APIError = APIError
    mod.APIConnectionError = APIConnectionError
    mod.APITimeoutError = APITimeoutError
    mod.APIStatusError = APIStatusError
    mod.BadRequestError = _status("BadRequestError", 400)
    mod.AuthenticationError = _status("AuthenticationError", 401)
    mod.PermissionDeniedError = _status("PermissionDeniedError", 403)
    mod.NotFoundError = _status("NotFoundError", 404)
    mod.RateLimitError = _status("RateLimitError", 429)
    mod.InternalServerError = _status("InternalServerError", 500)

    state = types.SimpleNamespace(result=None, client_kwargs=None, requests=[])

    class _Messages:
        def create(self, **kwargs):
            state.requests.append(kwargs)
            if isinstance(state.result, BaseException):
                raise state.result
            return state.result

    class Anthropic:
        def __init__(self, **kwargs):
            state.client_kwargs = kwargs
            self.messages = _Messages()

    mod.Anthropic = Anthropic
    mod.state = state
    return mod


@pytest.fixture
def fake_anthropic(monkeypatch):
    """安装假的 anthropic 模块。用 `fake_anthropic.state.result = 响应或异常` 设定下一次调用的结果。"""
    mod = _build_fake_anthropic()
    monkeypatch.setitem(sys.modules, "anthropic", mod)
    return mod


@pytest.fixture
def story():
    from autismcare.generate import sample_script
    return sample_script()


@pytest.fixture
def training():
    from autismcare.generate import sample_training
    return sample_training()
