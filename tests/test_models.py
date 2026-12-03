"""数据模型:输入规格的边界、输出文件夹名的清洗。"""

import pytest
from pydantic import ValidationError

from autismcare.models import (
    PracticeTrial, SentenceType, StorySpec, TrainingSpec, _slugify, ensure_dir,
)


class TestSlugify:
    def test_keeps_chinese_and_replaces_whitespace(self):
        assert _slugify("  第一次 去看牙医 ") == "第一次_去看牙医"

    def test_strips_characters_illegal_in_file_names(self):
        assert _slugify('a/b\\c:d*e?f"g<h>i|j') == "abcdefghij"

    def test_truncates_to_40_characters(self):
        assert len(_slugify("很" * 100)) == 40

    def test_empty_stays_empty(self):
        assert _slugify("   ") == ""


class TestStorySpec:
    def test_defaults(self):
        spec = StorySpec(situation="第一天上幼儿园")
        assert (spec.child_name, spec.age, spec.reading_level) == ("小朋友", 6, "simple")
        assert spec.interests == []

    def test_situation_is_required(self):
        with pytest.raises(ValidationError):
            StorySpec()

    @pytest.mark.parametrize("age", [1, 19, -3])
    def test_age_out_of_range_is_rejected(self, age):
        with pytest.raises(ValidationError):
            StorySpec(situation="x", age=age)

    @pytest.mark.parametrize("age", [2, 18])
    def test_age_boundaries_are_accepted(self, age):
        assert StorySpec(situation="x", age=age).age == age

    def test_slug_prefers_explicit_project_slug(self):
        assert StorySpec(situation="看牙医", project_slug="dentist visit").resolved_slug() == "dentist_visit"

    def test_slug_falls_back_to_situation(self):
        assert StorySpec(situation="第一次去看牙医").resolved_slug() == "第一次去看牙医"

    def test_slug_falls_back_to_story_when_nothing_usable(self):
        assert StorySpec(situation="???").resolved_slug() == "story"


class TestTrainingSpec:
    def test_slug_order_explicit_then_target_then_area(self):
        assert TrainingSpec(project_slug="a b").resolved_slug() == "a_b"
        assert TrainingSpec(skill_target="轮流玩").resolved_slug() == "轮流玩"
        assert TrainingSpec(skill_area="regulation_strategies").resolved_slug() == "regulation_strategies"
        assert TrainingSpec().resolved_slug() == "training"


class TestPracticeTrial:
    def _trial(self, **kw):
        base = dict(index=1, prompt_zh="p", prompt_en="p", answer_zh="a", answer_en="a",
                    reinforce_zh="r", reinforce_en="r")
        return PracticeTrial(**{**base, **kw})

    @pytest.mark.parametrize("pause", [1.9, 10.1])
    def test_pause_outside_2_to_10_seconds_is_rejected(self, pause):
        with pytest.raises(ValidationError):
            self._trial(pause_seconds=pause)

    def test_default_pause_leaves_time_to_answer(self):
        assert self._trial().pause_seconds == 4.0


def test_sentence_types_are_the_four_gray_types():
    assert {t.value for t in SentenceType} == {"descriptive", "perspective", "affirmative", "directive"}


def test_ensure_dir_creates_nested_and_is_idempotent(tmp_path):
    target = tmp_path / "a" / "b"
    assert ensure_dir(target) == target and target.is_dir()
    assert ensure_dir(target) == target
