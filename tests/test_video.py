"""合成层:ffmpeg 命令的构造,以及 ffmpeg 不可用 / 失败时的报错。"""

import shutil
import sys

import pytest

from autismcare import video
from autismcare.errors import MediaError


@pytest.fixture
def commands(monkeypatch):
    """不真的运行 ffmpeg,只记录将要执行的命令。"""
    recorded = []
    monkeypatch.setattr(video, "_run", recorded.append)
    monkeypatch.setattr(video, "ffmpeg_exe", lambda: "ffmpeg")
    return recorded


class TestFfmpegDiscovery:
    def test_system_ffmpeg_is_preferred(self, monkeypatch):
        monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/ffmpeg")
        assert video.ffmpeg_exe() == "/usr/bin/ffmpeg"

    def test_falls_back_to_the_bundled_binary(self, monkeypatch):
        monkeypatch.setattr(shutil, "which", lambda name: None)
        monkeypatch.setitem(sys.modules, "imageio_ffmpeg",
                            type(sys)("imageio_ffmpeg"))
        sys.modules["imageio_ffmpeg"].get_ffmpeg_exe = lambda: "/bundled/ffmpeg"
        assert video.ffmpeg_exe() == "/bundled/ffmpeg"

    def test_no_ffmpeg_anywhere_explains_how_to_get_one(self, monkeypatch):
        monkeypatch.setattr(shutil, "which", lambda name: None)
        monkeypatch.setitem(sys.modules, "imageio_ffmpeg", None)
        with pytest.raises(MediaError) as info:
            video.ffmpeg_exe()
        assert "未找到 ffmpeg" in str(info.value) and "imageio-ffmpeg" in info.value.hint


class TestRun:
    def test_binary_that_cannot_start(self, tmp_path):
        with pytest.raises(MediaError, match="无法启动 ffmpeg"):
            video._run([str(tmp_path / "no-such-ffmpeg"), "-version"])

    def test_non_zero_exit_reports_the_tail_of_stderr(self):
        failing = [sys.executable, "-c", "import sys; sys.stderr.write('Invalid data found'); sys.exit(3)"]
        with pytest.raises(MediaError) as info:
            video._run(failing)
        assert "exit 3" in str(info.value) and "Invalid data found" in str(info.value)
        assert "--keep-temp" in info.value.hint

    def test_media_error_is_still_a_runtime_error(self):
        with pytest.raises(RuntimeError):
            video._run([sys.executable, "-c", "raise SystemExit(1)"])

    def test_success_is_silent(self):
        assert video._run([sys.executable, "-c", "pass"]) is None


class TestCommands:
    def test_chinese_only_audio_is_narration_plus_tail_silence(self, tmp_path, commands):
        video.make_scene_audio(tmp_path / "zh.mp3", None, tmp_path / "out.m4a", tail=4.0)
        cmd = commands[0]
        assert cmd.count("-i") == 2 and "concat=n=2:v=0:a=1[out]" in cmd[cmd.index("-filter_complex") + 1]
        assert cmd[cmd.index("-t") + 1] == "4.0"            # 练习回合的"留白"时长原样进入命令

    def test_bilingual_audio_inserts_a_gap_between_languages(self, tmp_path, commands):
        video.make_scene_audio(tmp_path / "zh.mp3", tmp_path / "en.mp3", tmp_path / "out.m4a")
        cmd = commands[0]
        assert cmd.count("-i") == 4 and "concat=n=4:v=0:a=1[out]" in cmd[cmd.index("-filter_complex") + 1]
        assert [cmd[i + 1] for i, a in enumerate(cmd) if a == "-t"] == [str(video.SCENE_GAP), str(video.SCENE_TAIL)]

    def test_clip_is_normalised_to_the_standard_canvas(self, tmp_path, commands):
        video.make_scene_clip(tmp_path / "a.png", tmp_path / "a.m4a", tmp_path / "a.mp4")
        cmd = commands[0]
        vf = cmd[cmd.index("-vf") + 1]
        assert "scale=1280:720:force_original_aspect_ratio=decrease" in vf and "pad=1280:720" in vf
        assert "-shortest" in cmd and cmd[cmd.index("-r") + 1] == "25"

    def test_concat_list_uses_absolute_forward_slash_paths(self, tmp_path, commands):
        clips = [tmp_path / "clip 01.mp4", tmp_path / "clip_02.mp4"]
        video.concat_clips(clips, tmp_path / "final.mp4", tmp_path / "work")
        lines = (tmp_path / "work" / "concat_list.txt").read_text(encoding="utf-8").splitlines()
        assert len(lines) == 2 and all(line.startswith("file '") and "\\" not in line for line in lines)
        assert lines[0].endswith("clip 01.mp4'")
        assert commands[0][-1] == str(tmp_path / "final.mp4") and "copy" in commands[0]
