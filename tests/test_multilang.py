"""逐语言成片:同一套无字底帧配不同语言的字幕与旁白。"""

import pytest
from PIL import Image

from autismcare import multilang
from autismcare.content_v2 import load_v2

from .conftest import REPO_ROOT

V2 = REPO_ROOT / "scripts" / "naming_feelings.v2.json"


@pytest.fixture(scope="module")
def module():
    return load_v2(V2)


@pytest.fixture(scope="module")
def beats(module):
    return multilang.build_beats(module, ["zh", "en"])


def beat(beats, name):
    return next(b for b in beats if b.name == name)


class TestBuildBeats:
    def test_sequence_matches_the_content_models_beat_order(self, module, beats):
        """beat 序号决定取哪张底帧(_illus/NN_name.png),必须与出图时的顺序一致。"""
        assert [b.name for b in beats] == module.beat_order()
        assert [b.idx for b in beats] == list(range(len(beats)))

    def test_chinese_narration_adds_spoken_lead_ins_but_english_does_not(self, module, beats):
        answer = beat(beats, "trial1_answer")
        trial = module.practice_trials[0]
        assert answer.narr["zh"] == "可以这样说:" + trial.answer.zh
        assert answer.narr["en"] == trial.answer.en

    def test_choice_page_asks_the_child_in_chinese(self, module, beats):
        choice = beat(beats, "choice")
        assert choice.narr["zh"].endswith("你会怎么做呢?") and choice.narr["en"] == module.social_choice.scenario.en
        assert "A. " in choice.note["zh"] and "B. " in choice.note["en"]

    def test_prompt_page_holds_the_configured_pause(self, module, beats):
        prompt = beat(beats, "trial1_prompt")
        assert prompt.tail == module.practice_trials[0].pause_seconds
        assert prompt.note["zh"] == multilang.YOUR_TURN_NOTE["zh"] and prompt.note["en"] == multilang.YOUR_TURN_NOTE["en"]

    def test_step_subtitle_and_narration_are_kept_separate(self, module, beats):
        step = beat(beats, "step1")
        assert step.subtitle.zh == module.steps[0].text.zh and step.narr["zh"] == module.steps[0].narration.zh

    def test_review_page_carries_the_disclaimer_note(self, beats):
        assert "不替代专业诊疗" in beat(beats, "review").note["zh"]


class TestRenderFrames:
    def test_missing_base_frame_names_the_file(self, tmp_path, beats):
        with pytest.raises(FileNotFoundError, match="00_title.png"):
            multilang.render_frames(beats, "zh", tmp_path / "_illus", tmp_path / "scenes_zh")

    def test_frames_are_rendered_per_language_from_the_shared_base(self, tmp_path, beats):
        illus = tmp_path / "_illus"
        illus.mkdir()
        for b in beats[:3]:
            Image.effect_noise((1024, 768), 60).convert("RGB").save(illus / f"{b.idx:02d}_{b.name}.png")
        frames = multilang.render_frames(beats[:3], "en", illus, tmp_path / "scenes_en")
        assert [f.name for f in frames] == ["00_title.png", "01_intro.png", "02_step1.png"]
        with Image.open(frames[0]) as im:
            assert im.size == (1280, 720)
