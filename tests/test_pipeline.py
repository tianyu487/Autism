"""端到端编排。

- 小游戏管线不需要配音 / ffmpeg,直接完整跑;
- 视频管线的 integration 测试**真实调用 ffmpeg**(配音用一段静音代替,插画关闭)——
  验证从脚本到 final.mp4 的整条媒体链路,但不联网。
"""

import shutil
import subprocess

import pytest

from autismcare import pipeline, tts, video
from autismcare.errors import GenerationError, TTSError
from autismcare.models import StorySpec, TrainingSpec

from .conftest import REPO_ROOT


@pytest.fixture
def silent_tts(monkeypatch, tmp_path_factory):
    """用 ffmpeg 生成一小段静音 mp3 充当配音;返回每次调用的 (文本, 语言) 记录。"""
    clip = tmp_path_factory.mktemp("tts") / "silence.mp3"
    subprocess.run(
        [video.ffmpeg_exe(), "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", "0.2",
         "-c:a", "libmp3lame", "-b:a", "32k", str(clip)],
        check=True, capture_output=True,
    )
    calls = []

    def fake_synth(text, lang, out_path, **kwargs):
        calls.append((text, lang))
        shutil.copyfile(clip, out_path)
        return out_path

    monkeypatch.setattr(tts, "synth", fake_synth)
    return calls


def duration_seconds(mp4) -> float:
    """用 ffmpeg 读出成片时长(stderr 里的 Duration 行)。"""
    proc = subprocess.run([video.ffmpeg_exe(), "-i", str(mp4)], capture_output=True, text=True, errors="replace")
    h, m, s = proc.stderr.split("Duration: ")[1].split(",")[0].split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


# ---------------------------------------------------------------------------
# 脚本来源的优先级
# ---------------------------------------------------------------------------
class TestScriptSource:
    def test_ai_mode_without_a_spec_is_a_programming_error(self, tmp_path):
        for run in (pipeline.run_pipeline, pipeline.run_training_pipeline, pipeline.run_game_pipeline):
            with pytest.raises(ValueError, match="需要提供 spec"):
                run(out_root=tmp_path)

    def test_generation_failure_propagates_before_anything_is_written(self, tmp_path, fake_anthropic):
        fake_anthropic.state.result = fake_anthropic.AuthenticationError("bad key")
        with pytest.raises(GenerationError):
            pipeline.run_pipeline(spec=StorySpec(situation="理发"), out_root=tmp_path)
        assert list(tmp_path.iterdir()) == []

    def test_load_script_json(self):
        script = pipeline.load_script_json(REPO_ROOT / "scripts" / "lele_dentist.json")
        assert script.scenes and script.title_zh


# ---------------------------------------------------------------------------
# 小游戏管线(无需配音 / ffmpeg)
# ---------------------------------------------------------------------------
class TestGamePipeline:
    def test_sample_module_becomes_a_playable_bundle(self, tmp_path):
        result = pipeline.run_game_pipeline(no_ai=True, out_root=tmp_path, slug="my game")
        out = tmp_path / "my_game"
        assert result["out_dir"] == out and result["passed"] and result["review_required"]
        assert result["game_html"] == out / "game.html" and result["game_html"].stat().st_size > 5000
        assert result["n_cards"] == 4 and len(list((out / "images").glob("card_*.png"))) == 4
        for name in ("module.json", "script.md", "citations.md", "guide.md", "DISCLAIMER.txt"):
            assert (out / name).is_file()

    def test_module_failing_the_gate_is_published_as_a_draft(self, tmp_path, training):
        blocked = training.model_copy(update={"intro_zh": "不听话的孩子会被惩罚。"})
        result = pipeline.run_game_pipeline(module=blocked, out_root=tmp_path, slug="g")
        assert not result["passed"] and result["blocked"]
        assert result["game_html"].name == "game_DRAFT_needs_fix.html"
        assert "未通过基础校验" in (tmp_path / "g" / "guide.md").read_text(encoding="utf-8")

    def test_slug_defaults_to_spec_then_title(self, tmp_path, training):
        by_title = pipeline.run_game_pipeline(module=training, out_root=tmp_path)
        assert by_title["out_dir"].name == training.title_zh
        by_spec = pipeline.run_game_pipeline(module=training, spec=TrainingSpec(skill_target="轮流玩"),
                                             out_root=tmp_path)
        assert by_spec["out_dir"].name == "轮流玩"


# ---------------------------------------------------------------------------
# 训练模块:只出图 / 复用已有画面(不需要 ffmpeg)
# ---------------------------------------------------------------------------
class TestTrainingScenes:
    def test_scenes_only_renders_all_19_pages_and_stops(self, tmp_path, monkeypatch):
        monkeypatch.setattr(tts, "synth", lambda *a, **k: pytest.fail("只出图模式不应配音"))
        result = pipeline.run_training_pipeline(no_ai=True, out_root=tmp_path, slug="t", scenes_only=True)
        names = sorted(p.name for p in result["scenes_dir"].glob("*.png"))
        assert result["n_scenes"] == 19 and len(names) == 19
        assert names[0] == "00_title.png" and names[-1] == "18_review.png"
        assert "final_mp4" not in result

    def test_reuse_scenes_keeps_hand_edited_pages_untouched(self, tmp_path):
        pipeline.run_training_pipeline(no_ai=True, out_root=tmp_path, slug="t", scenes_only=True)
        edited = tmp_path / "t" / "scenes" / "02_step1.png"
        marker = edited.read_bytes() + b"hand-edited"
        edited.write_bytes(marker)
        other = tmp_path / "t" / "scenes" / "03_step2.png"
        other.unlink()

        pipeline.run_training_pipeline(no_ai=True, out_root=tmp_path, slug="t", scenes_only=True, reuse_scenes=True)
        assert edited.read_bytes() == marker         # 手改的页原样保留
        assert other.is_file()                        # 缺失的页被补回

    def test_without_reuse_scenes_pages_are_redrawn(self, tmp_path):
        pipeline.run_training_pipeline(no_ai=True, out_root=tmp_path, slug="t", scenes_only=True)
        page = tmp_path / "t" / "scenes" / "02_step1.png"
        original = page.read_bytes()
        page.write_bytes(original + b"hand-edited")
        pipeline.run_training_pipeline(no_ai=True, out_root=tmp_path, slug="t", scenes_only=True)
        assert page.read_bytes() == original


def test_collect_video_copies_into_the_shared_library(tmp_path):
    final = tmp_path / "output" / "calm" / "final.mp4"
    final.parent.mkdir(parents=True)
    final.write_bytes(b"mp4")
    ok = pipeline.collect_video(final, "calm", True, tmp_path / "output")
    draft = pipeline.collect_video(final, "calm", False, tmp_path / "output")
    assert (ok.parent.name, ok.name, draft.name) == ("videos", "calm.mp4", "calm_DRAFT.mp4")
    assert (tmp_path / "videos" / "calm.mp4").read_bytes() == b"mp4"
    assert final.exists()                              # 只复制、不移动


# ---------------------------------------------------------------------------
# 视频管线:真实 ffmpeg
# ---------------------------------------------------------------------------
@pytest.mark.integration
class TestVideoPipeline:
    def test_story_becomes_a_playable_video_with_its_bundle(self, tmp_path, silent_tts):
        result = pipeline.run_pipeline(no_ai=True, out_root=tmp_path, slug="dentist")
        out = tmp_path / "dentist"
        assert result["passed"] and result["final_mp4"] == out / "final.mp4"
        assert duration_seconds(result["final_mp4"]) == pytest.approx(9 * (0.2 + video.SCENE_TAIL), abs=1.5)
        assert len(list((out / "scenes").glob("*.png"))) == 9          # 标题 + 7 屏 + 结尾
        assert not (out / "_work").exists()                             # 临时文件已清理
        for name in ("script.json", "script.md", "citations.md", "guide.md", "DISCLAIMER.txt"):
            assert (out / name).is_file()

    def test_chinese_only_narration_by_default(self, tmp_path, silent_tts):
        pipeline.run_pipeline(no_ai=True, out_root=tmp_path, slug="s")
        assert len(silent_tts) == 9 and {lang for _, lang in silent_tts} == {"zh"}
        assert silent_tts[-1][0] == pipeline.CLOSING_ZH

    def test_english_narration_and_kept_temp_files(self, tmp_path, silent_tts):
        result = pipeline.run_pipeline(no_ai=True, out_root=tmp_path, slug="s", narrate_english=True, keep_temp=True)
        assert [lang for _, lang in silent_tts].count("en") == 9
        assert (result["out_dir"] / "_work" / "clip_00.mp4").is_file()

    def test_story_failing_the_gate_is_rendered_as_a_draft(self, tmp_path, silent_tts, story):
        blocked = story.model_copy(update={"scenes": story.scenes[:4]})
        result = pipeline.run_pipeline(script=blocked, out_root=tmp_path, slug="s")
        assert not result["passed"] and result["final_mp4"].name == "final_DRAFT_needs_fix.mp4"

    def test_training_module_becomes_video_cards_and_library_copy(self, tmp_path, silent_tts):
        result = pipeline.run_training_pipeline(no_ai=True, out_root=tmp_path / "output", slug="toys")
        assert result["passed"] and result["final_mp4"].stat().st_size > 10_000
        assert result["n_cards"] == 4 and len(silent_tts) == 19
        assert (tmp_path / "videos" / "toys.mp4").is_file()           # 汇总到集中视频库
        # 3 个练习回合各留白 4 秒让孩子作答:成片必须明显长于"没有留白"的时长
        assert duration_seconds(result["final_mp4"]) > 19 * 0.2 + 16 * video.SCENE_TAIL + 3 * 4.0 - 1.5

    def test_tts_failure_mid_run_surfaces_as_a_tts_error(self, tmp_path, monkeypatch):
        def failing(*args, **kwargs):
            raise TTSError("TTS 合成失败(后端=edge,已尝试 4 次):timeout", hint="检查网络")
        monkeypatch.setattr(tts, "synth", failing)
        with pytest.raises(TTSError):
            pipeline.run_pipeline(no_ai=True, out_root=tmp_path, slug="s")
        assert len(list((tmp_path / "s" / "scenes").glob("*.png"))) == 9   # 已渲染的画面保留,便于重跑
