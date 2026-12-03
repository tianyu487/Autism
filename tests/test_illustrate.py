"""插画层:提示词清洗(防止模型把对白画成乱码文字)、缓存、失败后回退到图标页。"""

import urllib.parse
import urllib.request

import pytest

from autismcare import illustrate

from .test_tts import FakeHttpResponse

PNG = b"\x89PNG" + b"0" * 3000        # 大于 2000 字节才被视为有效插画


@pytest.fixture
def pollinations(monkeypatch):
    """开启插画后端 + 可编排的图像服务。"""
    monkeypatch.setenv("AUTISMCARE_IMAGE", "pollinations")
    state = {"urls": [], "outcomes": [PNG]}

    def fake_urlopen(req, timeout=None):
        outcome = state["outcomes"][min(len(state["urls"]), len(state["outcomes"]) - 1)]
        state["urls"].append(urllib.parse.unquote(req.full_url))
        if isinstance(outcome, BaseException):
            raise outcome
        return FakeHttpResponse(outcome)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return state


class TestVisualPrompt:
    def test_quotes_are_removed(self):
        cleaned = illustrate.visual_prompt('a boy holding a sign “hello” and a \'toy\' car')
        assert not set("\"'“”") & set(cleaned)

    def test_speech_verbs_are_removed(self):
        cleaned = illustrate.visual_prompt("I can say can I have a turn with the red train")
        assert "say" not in cleaned.split() and "red train" in cleaned

    def test_question_part_is_dropped(self):
        assert illustrate.visual_prompt("a boy looks at a toy train? What will he do next") == "a boy looks at a toy train"

    def test_too_little_left_falls_back_to_a_generic_scene(self):
        assert illustrate.visual_prompt('"Hello?"') == "a warm gentle scene of friendly young children"

    def test_plain_description_is_unchanged(self):
        assert illustrate.visual_prompt("a boy washing hands at the sink") == "a boy washing hands at the sink"


class TestIllustration:
    def test_backend_none_returns_none_without_any_request(self, tmp_path):
        assert illustrate.illustration("a boy", tmp_path / "a.png") is None   # no_network 会拦下任何请求

    def test_downloads_and_saves(self, tmp_path, pollinations):
        out = illustrate.illustration("a boy washing hands at the sink", tmp_path / "x" / "a.png")
        assert out.read_bytes() == PNG

    def test_request_carries_prompt_style_anchors_and_fixed_seed(self, tmp_path, pollinations):
        illustrate.illustration("a boy washing hands at the sink", tmp_path / "a.png", anchors="ANCHOR BLOCK")
        url = pollinations["urls"][0]
        assert "a boy washing hands at the sink, ANCHOR BLOCK, " + illustrate.STYLE in url
        assert f"seed={illustrate.SEED}" in url and "model=flux" in url

    def test_anchors_survive_even_when_the_description_is_cleaned_away(self, tmp_path, pollinations):
        illustrate.illustration('"Hi?"', tmp_path / "a.png", anchors="a boy with chestnut hair")
        assert "a boy with chestnut hair" in pollinations["urls"][0]

    def test_per_page_seed_override(self, tmp_path, pollinations):
        illustrate.illustration("a boy washing hands", tmp_path / "a.png", seed=7)
        assert "seed=7" in pollinations["urls"][0]

    def test_cached_illustration_is_reused_without_a_request(self, tmp_path, pollinations):
        cached = tmp_path / "a.png"
        cached.write_bytes(PNG)
        assert illustrate.illustration("a boy washing hands", cached) == cached
        assert pollinations["urls"] == []

    def test_tiny_cached_file_is_not_trusted(self, tmp_path, pollinations):
        stale = tmp_path / "a.png"
        stale.write_bytes(b"error page")
        illustrate.illustration("a boy washing hands", stale)
        assert len(pollinations["urls"]) == 1 and stale.read_bytes() == PNG

    def test_flaky_service_is_retried_with_backoff(self, tmp_path, pollinations, sleeps):
        pollinations["outcomes"] = [TimeoutError("slow"), b"tiny", PNG]
        assert illustrate.illustration("a boy washing hands", tmp_path / "a.png") is not None
        assert len(pollinations["urls"]) == 3 and sleeps == [3.0, 6.0]

    def test_persistent_failure_returns_none_so_the_page_falls_back_to_icons(
            self, tmp_path, pollinations, monkeypatch, capsys):
        monkeypatch.setenv("AUTISMCARE_IMAGE_RETRIES", "3")
        pollinations["outcomes"] = [TimeoutError("slow")]
        assert illustrate.illustration("a boy washing hands", tmp_path / "a.png") is None
        assert len(pollinations["urls"]) == 3 and "回退到图标页" in capsys.readouterr().out

    def test_invalid_retry_setting_falls_back_to_eight_attempts(self, tmp_path, pollinations, monkeypatch):
        monkeypatch.setenv("AUTISMCARE_IMAGE_RETRIES", "lots")
        pollinations["outcomes"] = [TimeoutError("slow")]
        illustrate.illustration("a boy washing hands", tmp_path / "a.png")
        assert len(pollinations["urls"]) == 8
