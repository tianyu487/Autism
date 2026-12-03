"""配音层:后端选择、重试 / 退避,以及"重试没有意义的错误立刻失败"。"""

import sys
import types
import urllib.error
import urllib.request

import pytest

from autismcare import tts
from autismcare.errors import TTSError


class FakeHttpResponse:
    def __init__(self, body: bytes):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x", code, "err", {}, None)


@pytest.fixture
def edge(monkeypatch):
    """可编排的 edge 后端:outcomes 里依次放异常(失败)或字节串(成功写入的音频)。"""
    calls = types.SimpleNamespace(count=0, outcomes=[b"mp3"])

    def fake_edge(text, lang, out_path, rate, pitch):
        outcome = calls.outcomes[min(calls.count, len(calls.outcomes) - 1)]
        calls.count += 1
        if isinstance(outcome, BaseException):
            raise outcome
        out_path.write_bytes(outcome)

    monkeypatch.setattr(tts, "_synth_edge", fake_edge)
    return calls


@pytest.fixture
def azure(monkeypatch):
    """Azure 后端 + 可编排的 urlopen;记录每次请求。"""
    monkeypatch.setenv("AUTISMCARE_TTS", "azure")
    monkeypatch.setenv("AZURE_SPEECH_KEY", "test-key")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "eastasia")
    calls = types.SimpleNamespace(requests=[], outcomes=[b"mp3-bytes"])

    def fake_urlopen(req, timeout=None):
        outcome = calls.outcomes[min(len(calls.requests), len(calls.outcomes) - 1)]
        calls.requests.append(req)
        if isinstance(outcome, BaseException):
            raise outcome
        return FakeHttpResponse(outcome)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return calls


class TestBackendSelection:
    def test_edge_is_the_free_default(self):
        assert tts.backend() == "edge"

    def test_backend_and_voices_come_from_env(self, monkeypatch):
        monkeypatch.setenv("AUTISMCARE_TTS", "AZURE")
        monkeypatch.setenv("AUTISMCARE_ZH_VOICE", "zh-CN-XiaoyiNeural")
        assert tts.backend() == "azure" and tts.zh_voice() == "zh-CN-XiaoyiNeural"
        assert tts.en_voice() == tts.EN_VOICE


class TestSynth:
    @pytest.mark.parametrize("text", ["", "   ", None])
    def test_empty_text_is_rejected_before_any_call(self, tmp_path, edge, text):
        with pytest.raises(ValueError):
            tts.synth(text, "zh", tmp_path / "a.mp3")
        assert edge.count == 0

    def test_success_creates_parent_dirs_and_returns_the_path(self, tmp_path, edge, sleeps):
        out = tts.synth("你好", "zh", tmp_path / "nested" / "a.mp3")
        assert out.read_bytes() == b"mp3" and edge.count == 1 and sleeps == []

    def test_transient_failures_are_retried_with_linear_backoff(self, tmp_path, edge, sleeps):
        edge.outcomes = [ConnectionError("reset"), TimeoutError("slow"), b"mp3"]
        assert tts.synth("你好", "zh", tmp_path / "a.mp3").exists()
        assert edge.count == 3 and sleeps == pytest.approx([0.6, 1.2])

    def test_gives_up_after_four_attempts(self, tmp_path, edge, sleeps):
        edge.outcomes = [ConnectionError("no route to host")]
        with pytest.raises(TTSError) as info:
            tts.synth("你好", "zh", tmp_path / "a.mp3")
        assert edge.count == 4 and len(sleeps) == 3            # 最后一次失败后不再等待
        assert "已尝试 4 次" in str(info.value) and "no route to host" in str(info.value)
        assert "联网" in info.value.hint
        assert isinstance(info.value.__cause__, ConnectionError)

    def test_attempt_count_is_configurable(self, tmp_path, edge, monkeypatch):
        monkeypatch.setenv("AUTISMCARE_TTS_RETRIES", "2")
        edge.outcomes = [ConnectionError("x")]
        with pytest.raises(TTSError):
            tts.synth("你好", "zh", tmp_path / "a.mp3")
        assert edge.count == 2

    def test_empty_output_file_counts_as_a_failure(self, tmp_path, edge):
        edge.outcomes = [b"", b"", b"mp3"]
        assert tts.synth("你好", "zh", tmp_path / "a.mp3").stat().st_size == 3
        assert edge.count == 3

    def test_missing_dependency_fails_fast(self, tmp_path, edge, sleeps):
        edge.outcomes = [ImportError("No module named 'edge_tts'")]
        with pytest.raises(TTSError) as info:
            tts.synth("你好", "zh", tmp_path / "a.mp3")
        assert edge.count == 1 and sleeps == [] and "pip install" in info.value.hint

    def test_tts_error_is_still_a_runtime_error(self, tmp_path, edge):
        edge.outcomes = [ConnectionError("x")]
        with pytest.raises(RuntimeError):
            tts.synth("你好", "zh", tmp_path / "a.mp3")


class TestEdgeBackend:
    def test_voice_follows_language_and_rate_is_passed_through(self, tmp_path, monkeypatch):
        seen = []

        class Communicate:
            def __init__(self, text, voice, rate, pitch):
                seen.append((text, voice, rate, pitch))

            async def save(self, path):
                open(path, "wb").write(b"x")

        monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=Communicate))
        tts.synth("你好", "zh", tmp_path / "zh.mp3")
        tts.synth("Hello", "en", tmp_path / "en.mp3")
        assert seen == [("你好", tts.ZH_VOICE, "-12%", "+0Hz"), ("Hello", tts.EN_VOICE, "-12%", "+0Hz")]


class TestAzureBackend:
    def test_missing_credentials_fail_immediately_without_retrying(self, tmp_path, azure, sleeps, monkeypatch):
        monkeypatch.delenv("AZURE_SPEECH_KEY")
        with pytest.raises(TTSError) as info:
            tts.synth("你好", "zh", tmp_path / "a.mp3")
        assert azure.requests == [] and sleeps == []
        assert info.value.retryable is False and "--tts edge" in info.value.hint

    def test_request_targets_the_region_with_key_and_ssml(self, tmp_path, azure):
        tts.synth("轮到你 <试试>", "zh", tmp_path / "a.mp3")
        req = azure.requests[0]
        headers = {k.lower(): v for k, v in req.header_items()}
        ssml = req.data.decode("utf-8")
        assert req.full_url == "https://eastasia.tts.speech.microsoft.com/cognitiveservices/v1"
        assert headers["ocp-apim-subscription-key"] == "test-key"
        assert 'xml:lang="zh-CN"' in ssml and f'<voice name="{tts.ZH_VOICE}">' in ssml
        assert '<mstts:express-as style="gentle"' in ssml and 'rate="-6%"' in ssml
        assert "轮到你 &lt;试试&gt;" in ssml                     # 文本被转义,不会破坏 SSML

    def test_english_has_no_emotional_style(self, tmp_path, azure):
        tts.synth("Your turn", "en", tmp_path / "a.mp3")
        ssml = azure.requests[0].data.decode("utf-8")
        assert 'xml:lang="en-US"' in ssml and "express-as" not in ssml

    def test_style_is_configurable(self, tmp_path, azure, monkeypatch):
        monkeypatch.setenv("AUTISMCARE_AZURE_STYLE", "calm")
        tts.synth("你好", "zh", tmp_path / "a.mp3")
        assert 'style="calm"' in azure.requests[0].data.decode("utf-8")

    @pytest.mark.parametrize("code, expected", [
        (401, "鉴权失败"), (403, "鉴权失败"), (400, "拒绝了请求"), (404, "端点不存在"),
    ])
    def test_client_errors_are_not_retried(self, tmp_path, azure, sleeps, code, expected):
        azure.outcomes = [http_error(code)]
        with pytest.raises(TTSError) as info:
            tts.synth("你好", "zh", tmp_path / "a.mp3")
        assert len(azure.requests) == 1 and sleeps == []
        assert expected in str(info.value) and info.value.hint

    def test_rate_limit_is_retried_until_it_succeeds(self, tmp_path, azure, sleeps):
        azure.outcomes = [http_error(429), b"mp3-bytes"]
        assert tts.synth("你好", "zh", tmp_path / "a.mp3").read_bytes() == b"mp3-bytes"
        assert len(azure.requests) == 2 and len(sleeps) == 1

    def test_server_errors_are_retried_then_reported_with_their_hint(self, tmp_path, azure):
        azure.outcomes = [http_error(503)]
        with pytest.raises(TTSError) as info:
            tts.synth("你好", "zh", tmp_path / "a.mp3")
        assert len(azure.requests) == 4 and "HTTP 503" in str(info.value) and "稍后重试" in info.value.hint

    def test_network_errors_are_retried(self, tmp_path, azure):
        azure.outcomes = [urllib.error.URLError("dns"), b"mp3-bytes"]
        assert tts.synth("你好", "zh", tmp_path / "a.mp3").exists() and len(azure.requests) == 2

    def test_empty_audio_is_retried(self, tmp_path, azure):
        azure.outcomes = [b"", b"mp3-bytes"]
        assert tts.synth("你好", "zh", tmp_path / "a.mp3").exists() and len(azure.requests) == 2


def test_bilingual_scene_produces_one_file_per_language(tmp_path, edge):
    zh, en = tts.synth_scene_bilingual("你好", "Hello", tmp_path, 3)
    assert (zh.name, en.name) == ("scene_03_zh.mp3", "scene_03_en.mp3")
