"""Claude 调用层:提示词构造、结构化输出解析,以及每一类 API 失败如何变成可读的 GenerationError。

用假的 anthropic 模块(conftest.fake_anthropic)代替真实 SDK —— 不联网、不需要密钥。
"""

import json
import sys

import pytest

from autismcare import generate as G
from autismcare.errors import ConfigError, GenerationError
from autismcare.models import StorySpec, StoryScript, TrainingModule, TrainingSpec

from .conftest import FakeResponse

SPEC = StorySpec(situation="第一次去看牙医", child_name="乐乐", age=6, interests=["恐龙", "小汽车"],
                 sensory_notes="对强光敏感")


def story_json(story) -> str:
    return story.model_dump_json()


# ---------------------------------------------------------------------------
# 提示词
# ---------------------------------------------------------------------------
class TestPrompts:
    def test_system_prompt_carries_the_evidence_based_constraints(self):
        prompt = G.build_system_prompt()
        assert ">= 2.0" in prompt                       # 句型基本比来自 safety_rules.yaml
        assert "descriptive" in prompt and "directive" in prompt
        assert "gray_garand_1993" in prompt             # 可选引用 id 来自方法库
        assert "治愈" in prompt                          # 明令禁止疗效承诺

    def test_user_prompt_personalises_with_the_child_profile(self):
        prompt = G.build_user_prompt(SPEC)
        for expected in ("第一次去看牙医", "乐乐", "6 岁", "恐龙、小汽车", "对强光敏感"):
            assert expected in prompt

    def test_user_prompt_marks_missing_optional_fields(self):
        prompt = G.build_user_prompt(StorySpec(situation="理发"))
        assert prompt.count("(未提供)") == 2 and "请你根据情境合理推断" in prompt

    def test_training_system_prompt_adds_skill_library_citations(self):
        prompt = G.build_training_system_prompt("video_modeling", extra_citations=["gray_garand_1993"])
        assert "gray_garand_1993" in prompt

    def test_training_user_prompt_embeds_the_skill_context(self):
        spec = TrainingSpec(skill_area="regulation_strategies", child_name="乐乐")
        ctx = G.resolve_skill_context(spec)
        prompt = G.build_training_user_prompt(spec, ctx)
        assert ctx["area"]["name_zh"] in prompt and "乐乐" in prompt


class TestSchemasMatchModels:
    """手写的 JSON Schema 与 pydantic 模型必须同步,否则模型返回的合法 JSON 会在本地校验失败。"""

    def test_story_schema_fields_exist_on_the_model(self):
        assert set(G.STORY_SCHEMA["required"]) <= set(StoryScript.model_fields)
        scene_schema = G.STORY_SCHEMA["properties"]["scenes"]["items"]
        assert set(scene_schema["required"]) <= set(StoryScript.model_fields["scenes"].annotation.__args__[0].model_fields)

    def test_training_schema_fields_exist_on_the_model(self):
        assert set(G.TRAINING_SCHEMA["required"]) <= set(TrainingModule.model_fields)

    def test_built_in_samples_satisfy_the_schemas_required_keys(self, story, training):
        assert set(G.STORY_SCHEMA["required"]) <= set(story.model_dump())
        assert set(G.TRAINING_SCHEMA["required"]) <= set(training.model_dump())


# ---------------------------------------------------------------------------
# 成功路径
# ---------------------------------------------------------------------------
class TestGenerateScript:
    def test_returns_a_validated_script(self, fake_anthropic, story):
        fake_anthropic.state.result = FakeResponse(story_json(story))
        script = G.generate_script(SPEC)
        assert isinstance(script, StoryScript) and script.title_zh == story.title_zh

    def test_request_uses_structured_output_and_the_default_model(self, fake_anthropic, story):
        fake_anthropic.state.result = FakeResponse(story_json(story))
        G.generate_script(SPEC)
        request = fake_anthropic.state.requests[0]
        assert request["model"] == G.DEFAULT_MODEL
        assert request["output_config"] == {"format": {"type": "json_schema", "schema": G.STORY_SCHEMA}}
        assert request["messages"][0]["content"] == G.build_user_prompt(SPEC)

    def test_explicit_model_overrides_the_default(self, fake_anthropic, story):
        fake_anthropic.state.result = FakeResponse(story_json(story))
        G.generate_script(SPEC, model="claude-test-model")
        assert fake_anthropic.state.requests[0]["model"] == "claude-test-model"

    def test_thinking_block_before_the_text_block_is_skipped(self, fake_anthropic, story):
        fake_anthropic.state.result = FakeResponse(story_json(story), with_thinking=True)
        assert G.generate_script(SPEC).scenes

    def test_sdk_retries_three_times_by_default(self, fake_anthropic, story):
        fake_anthropic.state.result = FakeResponse(story_json(story))
        G.generate_script(SPEC)
        assert fake_anthropic.state.client_kwargs == {"max_retries": 3}

    def test_retries_and_timeout_are_configurable(self, fake_anthropic, story, monkeypatch):
        monkeypatch.setenv("AUTISMCARE_API_RETRIES", "0")
        monkeypatch.setenv("AUTISMCARE_API_TIMEOUT", "45")
        fake_anthropic.state.result = FakeResponse(story_json(story))
        G.generate_script(SPEC)
        assert fake_anthropic.state.client_kwargs == {"max_retries": 0, "timeout": 45.0}

    def test_invalid_retry_setting_falls_back_to_default(self, fake_anthropic, story, monkeypatch):
        monkeypatch.setenv("AUTISMCARE_API_RETRIES", "many")
        fake_anthropic.state.result = FakeResponse(story_json(story))
        G.generate_script(SPEC)
        assert fake_anthropic.state.client_kwargs["max_retries"] == 3


class TestGenerateTraining:
    def test_defaults_to_video_modeling(self, fake_anthropic, training):
        fake_anthropic.state.result = FakeResponse(training.model_dump_json())
        module = G.generate_training(TrainingSpec(skill_target="轮流玩玩具"))
        assert isinstance(module, TrainingModule) and module.method_id == "video_modeling"

    def test_explicit_method_wins_and_is_recorded_on_the_module(self, fake_anthropic, training):
        fake_anthropic.state.result = FakeResponse(training.model_dump_json())
        module = G.generate_training(TrainingSpec(skill_target="x", method_id="cognitive_behavioral"))
        assert module.method_id == "cognitive_behavioral"

    def test_skill_area_picks_method_from_the_skill_library(self, fake_anthropic, training):
        fake_anthropic.state.result = FakeResponse(training.model_dump_json())
        module = G.generate_training(TrainingSpec(skill_area="regulation_strategies"))
        assert module.method_id == "visual_supports"
        assert "regulation_strategies" in fake_anthropic.state.requests[0]["messages"][0]["content"] \
            or "调节" in fake_anthropic.state.requests[0]["messages"][0]["content"]


class TestResolveSkillContext:
    def test_no_skill_area_means_no_context(self):
        assert G.resolve_skill_context(TrainingSpec(skill_target="x")) is None

    def test_context_carries_domain_method_and_citations(self):
        ctx = G.resolve_skill_context(TrainingSpec(skill_area="regulation_strategies"))
        assert ctx["domain_id"] == "emotional_regulation" and ctx["method_id"] == "visual_supports"
        assert ctx["levels"] and isinstance(ctx["citations"], list)

    def test_unknown_skill_area_lists_the_available_ones(self):
        with pytest.raises(ConfigError) as exc:
            G.resolve_skill_context(TrainingSpec(skill_area="no_such_area"))
        assert "emotional_regulation/regulation_strategies" in str(exc.value)
        assert "--list-skills" in exc.value.hint

    def test_ambiguous_skill_area_requires_a_domain(self):
        with pytest.raises(ConfigError) as exc:
            G.resolve_skill_context(TrainingSpec(skill_area="self_monitoring"))
        assert "cognitive_flexibility" in str(exc.value) and "emotional_regulation" in str(exc.value)
        assert "--domain" in exc.value.hint

    @pytest.mark.parametrize("domain", ["cognitive_flexibility", "emotional_regulation"])
    def test_explicit_domain_resolves_the_ambiguity(self, domain):
        ctx = G.resolve_skill_context(TrainingSpec(skill_area="self_monitoring", skill_domain=domain))
        assert ctx["domain_id"] == domain


# ---------------------------------------------------------------------------
# API 失败 → GenerationError
# ---------------------------------------------------------------------------
class TestApiFailures:
    def _fail_with(self, fake, exc):
        fake.state.result = exc
        with pytest.raises(GenerationError) as info:
            G.generate_script(SPEC)
        return info.value

    @pytest.mark.parametrize("exc_name, expected", [
        ("APITimeoutError", "超时"),
        ("APIConnectionError", "无法连接"),
        ("AuthenticationError", "鉴权失败"),
        ("PermissionDeniedError", "拒绝访问"),
        ("NotFoundError", "找不到模型"),
        ("RateLimitError", "限流"),
        ("BadRequestError", "拒绝了请求"),
        ("InternalServerError", "暂时不可用"),
    ])
    def test_each_sdk_error_gets_a_specific_explanation(self, fake_anthropic, exc_name, expected):
        error = self._fail_with(fake_anthropic, getattr(fake_anthropic, exc_name)("boom"))
        assert expected in str(error)

    def test_overloaded_529_is_reported_as_temporary(self, fake_anthropic):
        error = self._fail_with(fake_anthropic, fake_anthropic.APIStatusError("overloaded", status_code=529))
        assert "529" in str(error) and "稍后重试" in error.hint

    def test_unrecognised_sdk_error_keeps_its_type_and_message(self, fake_anthropic):
        error = self._fail_with(fake_anthropic, fake_anthropic.AnthropicError("weird"))
        assert "AnthropicError" in str(error) and "weird" in str(error)

    def test_every_api_failure_points_to_the_offline_alternatives(self, fake_anthropic):
        error = self._fail_with(fake_anthropic, fake_anthropic.RateLimitError("slow down"))
        assert "--no-ai" in error.hint and "--script" in error.hint

    def test_original_exception_is_chained_for_debugging(self, fake_anthropic):
        original = fake_anthropic.AuthenticationError("invalid x-api-key")
        assert self._fail_with(fake_anthropic, original).__cause__ is original

    def test_generation_error_is_still_a_runtime_error(self, fake_anthropic):
        """向后兼容:原实现抛 RuntimeError,已有的 except RuntimeError 仍然接得住。"""
        fake_anthropic.state.result = fake_anthropic.RateLimitError("x")
        with pytest.raises(RuntimeError):
            G.generate_script(SPEC)

    def test_missing_api_key_reported_by_the_sdk_as_type_error(self, fake_anthropic):
        error = self._fail_with(fake_anthropic, TypeError(
            "Could not resolve authentication method. Expected either api_key or auth_token to be set."))
        assert "未找到 Anthropic API 密钥" in str(error) and ".env" in error.hint

    def test_outdated_sdk_rejecting_a_parameter(self, fake_anthropic):
        error = self._fail_with(fake_anthropic, TypeError(
            "create() got an unexpected keyword argument 'output_config'"))
        assert "output_config" in str(error) and "pip install -U anthropic" in error.hint

    def test_sdk_not_installed(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "anthropic", None)   # 让 import anthropic 抛 ImportError
        with pytest.raises(GenerationError) as info:
            G.generate_script(SPEC)
        assert "未安装 anthropic" in str(info.value) and "--no-ai" in info.value.hint

    def test_training_generation_shares_the_same_error_handling(self, fake_anthropic):
        fake_anthropic.state.result = fake_anthropic.AuthenticationError("bad key")
        with pytest.raises(GenerationError, match="鉴权失败"):
            G.generate_training(TrainingSpec(skill_target="x"))


class TestMalformedResponses:
    def _fail_with(self, fake, response):
        fake.state.result = response
        with pytest.raises(GenerationError) as info:
            G.generate_script(SPEC)
        return info.value

    def test_refusal(self, fake_anthropic):
        assert "拒绝" in str(self._fail_with(fake_anthropic, FakeResponse(None, stop_reason="refusal")))

    def test_truncated_at_max_tokens(self, fake_anthropic, story):
        half = story_json(story)[:200]
        error = self._fail_with(fake_anthropic, FakeResponse(half, stop_reason="max_tokens"))
        assert "截断" in str(error)

    def test_no_text_block(self, fake_anthropic):
        error = self._fail_with(fake_anthropic, FakeResponse(None, with_thinking=True))
        assert "未返回结构化文本" in str(error)

    def test_invalid_json_reports_the_position(self, fake_anthropic):
        error = self._fail_with(fake_anthropic, FakeResponse('{"title_zh": "看牙医",'))
        assert "不是合法 JSON" in str(error) and "第 1 行" in str(error)

    def test_json_that_is_not_an_object(self, fake_anthropic):
        assert "不是对象" in str(self._fail_with(fake_anthropic, FakeResponse("[1, 2]")))

    def test_schema_violation_names_the_offending_fields(self, fake_anthropic, story):
        data = json.loads(story_json(story))
        del data["title_en"]
        data["scenes"][2]["sentence_type"] = "imperative"
        error = self._fail_with(fake_anthropic, FakeResponse(json.dumps(data)))
        assert "title_en" in str(error) and "scenes.2.sentence_type" in str(error)
        assert "2 处" in str(error)


class TestBuiltInSamples:
    def test_sample_script_is_a_complete_seven_scene_story(self, story):
        assert [s.index for s in story.scenes] == list(range(1, 8))

    def test_sample_training_has_every_section(self, training):
        assert training.steps and training.practice_trials and training.social_choice and training.visual_cards
