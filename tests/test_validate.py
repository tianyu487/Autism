"""安全门禁:句型配比、第一人称、黑名单用语、训练模块结构。

门禁决定产物是成品(final.mp4)还是草稿(final_DRAFT_needs_fix.mp4),是本项目的核心安全逻辑。
"""

import pytest

from autismcare.models import Scene, SentenceType, SocialChoiceScenario
from autismcare.validate import ValidationReport, validate_script, validate_training


def scene(index: int, kind: str = "descriptive", zh: str = "我坐在椅子上。", en: str = "I sit on the chair.",
          **kw) -> Scene:
    return Scene(index=index, sentence_type=SentenceType(kind), text_zh=zh, text_en=en,
                 narration_zh=kw.pop("narration_zh", zh), narration_en=kw.pop("narration_en", en),
                 visual_keyword="椅子", **kw)


def with_scenes(story, scenes):
    return story.model_copy(update={"scenes": scenes})


class TestReport:
    def test_error_blocks_and_fails(self):
        report = ValidationReport()
        report.add_error("x")
        assert (report.passed, report.blocked, report.errors) == (False, True, ["x"])

    def test_warning_does_not_block(self):
        report = ValidationReport()
        report.add_warning("x")
        assert report.passed and not report.blocked

    def test_professional_review_is_always_required(self, story):
        assert ValidationReport().review_required is True
        assert validate_script(story).review_required is True


class TestStoryValidation:
    def test_built_in_sample_passes_cleanly(self, story):
        report = validate_script(story)
        assert report.passed and not report.errors and not report.warnings

    def test_too_few_scenes_is_an_error(self, story):
        report = validate_script(with_scenes(story, [scene(i) for i in range(1, 5)]))
        assert not report.passed and any("场景数过少" in e for e in report.errors)

    def test_too_many_scenes_is_only_a_warning(self, story):
        report = validate_script(with_scenes(story, [scene(i) for i in range(1, 14)]))
        assert report.passed and any("场景数偏多" in w for w in report.warnings)

    def test_ratio_exactly_at_threshold_passes(self, story):
        scenes = [scene(i) for i in range(1, 5)] + [scene(5, "directive"), scene(6, "directive")]
        assert validate_script(with_scenes(story, scenes)).passed  # 4 描述 / 2 指导 = 2.0

    def test_ratio_below_threshold_is_an_error(self, story):
        scenes = [scene(i) for i in range(1, 4)] + [scene(4, "directive"), scene(5, "directive")]
        report = validate_script(with_scenes(story, scenes))  # 3 / 2 = 1.5
        assert not report.passed and any("句型基本比不达标" in e for e in report.errors)

    def test_perspective_and_affirmative_count_toward_the_descriptive_side(self, story):
        scenes = [scene(1, "perspective"), scene(2, "affirmative"), scene(3), scene(4),
                  scene(5, "directive"), scene(6, "directive")]
        assert validate_script(with_scenes(story, scenes)).passed

    def test_no_directive_sentence_is_a_gentle_reminder(self, story):
        report = validate_script(with_scenes(story, [scene(i) for i in range(1, 6)]))
        assert report.passed and any("没有任何指导句" in w for w in report.warnings)

    def test_missing_chinese_first_person_is_an_error(self, story):
        scenes = [scene(i, zh="孩子坐在椅子上。") for i in range(1, 6)]
        report = validate_script(with_scenes(story, scenes))
        assert any("第一人称" in e for e in report.errors)

    def test_missing_english_first_person_is_a_warning(self, story):
        scenes = [scene(i, en="The child sits down.") for i in range(1, 6)]
        report = validate_script(with_scenes(story, scenes))
        assert report.passed and any("first" in w.lower() or "第一人称" in w for w in report.warnings)

    def test_overlong_scene_text_is_a_warning(self, story):
        scenes = [scene(i) for i in range(1, 5)] + [scene(5, zh="我" + "慢" * 60)]
        report = validate_script(with_scenes(story, scenes))
        assert report.passed and any("第 5 屏中文偏长" in w for w in report.warnings)

    @pytest.mark.parametrize("word", ["可怕", "惩罚", "必须每次"])
    def test_banned_chinese_wording_blocks(self, story, word):
        scenes = [scene(i) for i in range(1, 5)] + [scene(5, zh=f"我觉得这{word}。")]
        report = validate_script(with_scenes(story, scenes))
        assert report.blocked and any(word in e for e in report.errors)

    def test_banned_wording_in_narration_only_is_still_caught(self, story):
        scenes = [scene(i) for i in range(1, 5)] + [scene(5, narration_zh="我听说这很可怕。")]
        assert validate_script(with_scenes(story, scenes)).blocked

    def test_banned_english_wording_is_case_insensitive(self, story):
        scenes = [scene(i) for i in range(1, 5)] + [scene(5, en="I think it is SCARY.")]
        report = validate_script(with_scenes(story, scenes))
        assert report.blocked and any("scary" in e for e in report.errors)


class TestTrainingValidation:
    def test_built_in_sample_passes_cleanly(self, training):
        report = validate_training(training)
        assert report.passed and not report.errors and not report.warnings

    def test_blank_objective_is_an_error(self, training):
        report = validate_training(training.model_copy(update={"learning_objective": "  "}))
        assert any("learning_objective" in e for e in report.errors)

    def test_too_few_steps_is_an_error(self, training):
        report = validate_training(training.model_copy(update={"steps": training.steps[:2]}))
        assert any("示范步骤过少" in e for e in report.errors)

    def test_too_many_steps_is_a_warning(self, training):
        report = validate_training(training.model_copy(update={"steps": training.steps * 2}))
        assert report.passed and any("示范步骤偏多" in w for w in report.warnings)

    def test_too_few_practice_trials_is_an_error(self, training):
        """没有"留白让孩子练"就不成其为训练 —— 这是训练模块最核心的门禁。"""
        report = validate_training(training.model_copy(update={"practice_trials": training.practice_trials[:1]}))
        assert any("练习回合过少" in e for e in report.errors)

    def test_too_many_practice_trials_is_a_warning(self, training):
        report = validate_training(training.model_copy(update={"practice_trials": training.practice_trials * 2}))
        assert report.passed and any("练习回合偏多" in w for w in report.warnings)

    def test_incomplete_trial_structure_is_an_error(self, training):
        broken = training.practice_trials[0].model_copy(update={"reinforce_zh": " "})
        report = validate_training(
            training.model_copy(update={"practice_trials": [broken, *training.practice_trials[1:]]}))
        assert any("回合结构不完整" in e for e in report.errors)

    def test_social_choice_is_optional(self, training):
        assert validate_training(training.model_copy(update={"social_choice": None})).passed

    def test_social_choice_needs_two_options(self, training):
        sc = training.social_choice
        one = SocialChoiceScenario(scenario_zh=sc.scenario_zh, scenario_en=sc.scenario_en, options=sc.options[:1])
        report = validate_training(training.model_copy(update={"social_choice": one}))
        assert any("至少要有 2 个选项" in e for e in report.errors)

    def test_social_option_without_outcome_is_an_error(self, training):
        sc = training.social_choice
        blank = sc.options[0].model_copy(update={"outcome_zh": ""})
        broken = sc.model_copy(update={"options": [blank, *sc.options[1:]]})
        report = validate_training(training.model_copy(update={"social_choice": broken}))
        assert any("缺少结果反馈" in e for e in report.errors)

    def test_few_visual_cards_is_a_warning(self, training):
        report = validate_training(training.model_copy(update={"visual_cards": training.visual_cards[:1]}))
        assert report.passed and any("配套图片偏少" in w for w in report.warnings)

    @pytest.mark.parametrize("field, label", [
        ("intro_zh", "开场"), ("review_zh", "收尾"),
    ])
    def test_banned_wording_is_scanned_across_the_whole_module(self, training, field, label):
        report = validate_training(training.model_copy(update={field: "不听话的孩子会被惩罚。"}))
        assert report.blocked and any(e.startswith(label) for e in report.errors)

    def test_banned_wording_in_reinforcement_is_caught(self, training):
        bad = training.practice_trials[1].model_copy(update={"reinforce_en": "Good, you are not a bad boy."})
        trials = [training.practice_trials[0], bad, training.practice_trials[2]]
        report = validate_training(training.model_copy(update={"practice_trials": trials}))
        assert any("练习第 2 回合" in e and "bad boy" in e for e in report.errors)

    def test_method_without_rule_file_falls_back_to_default_thresholds(self, training):
        report = validate_training(training.model_copy(update={"method_id": "only_in_registry"}))
        assert report.passed
