"""命令行:参数解析、配置覆盖,以及所有可预期失败的退出码与提示。

退出码约定:0 成功;1 运行期失败(外部服务 / ffmpeg);2 输入或配置有误;130 用户中断。
"""

import json

import pytest

from autismcare import cli
from autismcare.errors import AutismCareError, ConfigError, GenerationError, MediaError, TTSError

from .conftest import REPO_ROOT

EXAMPLE_CONFIG = str(REPO_ROOT / "config" / "example_story.yaml")


def run(argv, capsys):
    """运行 CLI,返回 (退出码, stdout, stderr)。"""
    code = cli.main([str(a) for a in argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.fixture
def pipeline_calls(monkeypatch):
    """把三条管线换成记录器,用于检查 CLI 传下去的参数。"""
    calls = {}

    def recorder(name):
        def fake(**kwargs):
            calls[name] = kwargs
            return {"out_dir": "o", "final_mp4": "o/final.mp4", "game_html": "o/game.html", "passed": True,
                    "review_required": True, "n_cards": 0, "images_dir": "o/images", "n_scenes": 0,
                    "scenes_dir": "o/scenes"}
        return fake

    monkeypatch.setattr(cli, "run_pipeline", recorder("story"))
    monkeypatch.setattr(cli, "run_training_pipeline", recorder("train"))
    monkeypatch.setattr(cli, "run_game_pipeline", recorder("game"))
    return calls


class TestParser:
    def test_a_subcommand_is_required(self):
        with pytest.raises(SystemExit) as info:
            cli.main([])
        assert info.value.code == 2

    def test_unknown_tts_backend_is_rejected_by_argparse(self):
        with pytest.raises(SystemExit):
            cli.main(["generate", "--no-ai", "--tts", "google"])

    def test_three_subcommands(self):
        parser = cli.build_parser()
        for command, func in (("generate", cli.cmd_generate), ("train", cli.cmd_train), ("game", cli.cmd_game)):
            assert parser.parse_args([command, "--no-ai"]).func is func


class TestGenerateCommand:
    def test_config_file_becomes_the_spec(self, pipeline_calls, capsys):
        code, out, _ = run(["generate", "--config", EXAMPLE_CONFIG], capsys)
        spec = pipeline_calls["story"]["spec"]
        assert code == 0 and "=== 完成 ===" in out
        assert (spec.child_name, spec.age, spec.situation) == ("乐乐", 6, "第一次去看牙医")
        assert spec.interests == ["恐龙", "小汽车"] and spec.project_slug == "dentist_visit"

    def test_command_line_overrides_the_config(self, pipeline_calls, capsys):
        run(["generate", "--config", EXAMPLE_CONFIG, "--name", "小雨", "--age", "4", "--situation", "理发",
             "--goal", "知道流程", "--slug", "haircut"], capsys)
        spec = pipeline_calls["story"]["spec"]
        assert (spec.child_name, spec.age, spec.situation, spec.goal) == ("小雨", 4, "理发", "知道流程")
        assert spec.project_slug == "haircut"

    def test_flags_are_passed_through(self, pipeline_calls, capsys, tmp_path):
        run(["generate", "--no-ai", "--out", tmp_path, "--en-audio", "--keep-temp", "--model", "m"], capsys)
        kwargs = pipeline_calls["story"]
        assert kwargs["no_ai"] and kwargs["narrate_english"] and kwargs["keep_temp"]
        assert kwargs["model"] == "m" and kwargs["out_root"] == tmp_path and kwargs["spec"] is None

    def test_tts_options_are_exported_for_the_tts_layer(self, pipeline_calls, capsys, monkeypatch):
        import os
        monkeypatch.setenv("AUTISMCARE_TTS", "edge")     # 让 monkeypatch 负责事后还原
        monkeypatch.setenv("AUTISMCARE_ZH_VOICE", "x")
        monkeypatch.setenv("AUTISMCARE_AZURE_STYLE", "x")
        run(["generate", "--no-ai", "--tts", "azure", "--zh-voice", "zh-CN-XiaoyiNeural", "--zh-style", "calm"],
            capsys)
        assert os.environ["AUTISMCARE_TTS"] == "azure"
        assert os.environ["AUTISMCARE_ZH_VOICE"] == "zh-CN-XiaoyiNeural"
        assert os.environ["AUTISMCARE_AZURE_STYLE"] == "calm"

    def test_script_file_is_loaded(self, pipeline_calls, capsys):
        run(["generate", "--script", REPO_ROOT / "scripts" / "lele_dentist.json"], capsys)
        assert pipeline_calls["story"]["script"].scenes

    def test_draft_result_is_called_out(self, monkeypatch, capsys):
        monkeypatch.setattr(cli, "run_pipeline", lambda **k: {
            "out_dir": "o", "final_mp4": "o/final_DRAFT_needs_fix.mp4", "passed": False, "review_required": True})
        code, out, _ = run(["generate", "--no-ai"], capsys)
        assert code == 0 and "未通过基础校验" in out


class TestTrainAndGameCommands:
    def test_list_skills_prints_every_domain(self, capsys):
        code, out, _ = run(["train", "--list-skills"], capsys)
        assert code == 0 and "emotional_regulation" in out and "regulation_strategies" in out
        assert out.count("# 领域") == 12

    def test_game_list_skills(self, capsys):
        code, out, _ = run(["game", "--list-skills"], capsys)
        assert code == 0 and "social_interaction" in out

    def test_training_spec_from_flags(self, pipeline_calls, capsys):
        run(["train", "--skill-area", "regulation_strategies", "--domain", "emotional_regulation",
             "--method", "cognitive_behavioral", "--interests", "恐龙,小汽车、 火车", "--name", "乐乐",
             "--scenes-only", "--reuse-scenes"], capsys)
        kwargs = pipeline_calls["train"]
        spec = kwargs["spec"]
        assert spec.interests == ["恐龙", "小汽车", "火车"]
        assert (spec.skill_area, spec.skill_domain, spec.method_id) == (
            "regulation_strategies", "emotional_regulation", "cognitive_behavioral")
        assert kwargs["scenes_only"] and kwargs["reuse_scenes"]

    def test_scenes_only_summary(self, pipeline_calls, capsys):
        _, out, _ = run(["train", "--no-ai", "--scenes-only"], capsys)
        assert "仅出图" in out and "训练视频" not in out

    def test_game_runs_end_to_end_from_a_course_file(self, capsys, tmp_path):
        code, out, _ = run(["game", "--script", REPO_ROOT / "config" / "calm_breathing_module.json",
                            "--out", tmp_path, "--slug", "calm", "--game-type", "match"], capsys)
        assert code == 0 and (tmp_path / "calm" / "game.html").is_file()
        assert "玩法:match" in out

    def test_game_runs_end_to_end_from_a_v2_file(self, capsys, tmp_path):
        code, _, _ = run(["game", "--script", REPO_ROOT / "scripts" / "naming_feelings.v2.json",
                          "--out", tmp_path, "--slug", "v2"], capsys)
        assert code == 0 and (tmp_path / "v2" / "module.json").is_file()


class TestInputErrors:
    """输入问题一律退出码 2,并指出是哪个文件 / 哪个字段。"""

    @pytest.mark.parametrize("command", ["generate", "train", "game"])
    def test_no_input_at_all(self, command, capsys):
        code, _, err = run([command], capsys)
        assert code == 2 and "缺少输入" in err

    def test_missing_config_file(self, capsys):
        code, _, err = run(["generate", "--config", "no/such.yaml"], capsys)
        assert code == 2 and "找不到配置文件:no/such.yaml" in err and "建议:" in err

    def test_config_that_is_not_valid_yaml(self, tmp_path, capsys):
        bad = tmp_path / "bad.yaml"
        bad.write_text("situation: [未闭合\nage: 6", encoding="utf-8")
        code, _, err = run(["generate", "--config", bad], capsys)
        assert code == 2 and "不是合法 YAML" in err

    def test_config_whose_top_level_is_a_list(self, tmp_path, capsys):
        bad = tmp_path / "list.yaml"
        bad.write_text("- situation: 理发\n", encoding="utf-8")
        code, _, err = run(["generate", "--config", bad], capsys)
        assert code == 2 and "顶层应为键值映射" in err

    def test_config_in_the_wrong_encoding(self, tmp_path, capsys):
        bad = tmp_path / "gbk.yaml"
        bad.write_bytes("situation: 第一次去看牙医\n".encode("gbk"))
        code, _, err = run(["generate", "--config", bad], capsys)
        assert code == 2 and "UTF-8" in err

    def test_field_out_of_range_names_the_field(self, capsys):
        code, _, err = run(["generate", "--situation", "理发", "--age", "40"], capsys)
        assert code == 2 and "age" in err and "18" in err

    def test_missing_script_file(self, capsys):
        code, _, err = run(["train", "--script", "no/such.json"], capsys)
        assert code == 2 and "找不到训练模块文件" in err

    def test_script_that_is_not_valid_json_reports_the_position(self, tmp_path, capsys):
        bad = tmp_path / "bad.json"
        bad.write_text('{\n  "title_zh": "洗手"\n  "title_en": "Washing hands"\n}', encoding="utf-8")
        code, _, err = run(["game", "--script", bad], capsys)
        assert code == 2 and "不是合法 JSON" in err and "第 3 行" in err

    def test_script_with_the_wrong_structure_lists_the_fields(self, tmp_path, capsys):
        data = json.loads((REPO_ROOT / "scripts" / "lele_dentist.json").read_text(encoding="utf-8"))
        del data["title_zh"]
        data["scenes"][0]["sentence_type"] = "imperative"
        bad = tmp_path / "bad.json"
        bad.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        code, _, err = run(["generate", "--script", bad], capsys)
        assert code == 2 and "title_zh" in err and "scenes.0.sentence_type" in err

    def test_many_field_errors_are_truncated(self, tmp_path, capsys):
        bad = tmp_path / "empty.json"
        bad.write_text("{}", encoding="utf-8")
        code, _, err = run(["train", "--script", bad], capsys)
        assert code == 2 and err.count("  - ") <= 8

    def test_unknown_skill_area(self, capsys):
        code, _, err = run(["game", "--skill-area", "no_such_area"], capsys)
        assert code == 2 and "技能区未找到" in err

    def test_ambiguous_skill_area(self, capsys):
        code, _, err = run(["game", "--skill-area", "transitions"], capsys)
        assert code == 2 and "--domain" in err


class TestRuntimeErrors:
    def test_claude_failure_exits_1_with_reason_and_advice(self, fake_anthropic, capsys, tmp_path):
        fake_anthropic.state.result = fake_anthropic.AuthenticationError("invalid x-api-key")
        code, _, err = run(["generate", "--situation", "理发", "--out", tmp_path], capsys)
        assert code == 1
        assert "错误:Claude API 鉴权失败" in err and "建议:" in err and "ANTHROPIC_API_KEY" in err
        assert "Traceback" not in err

    @pytest.mark.parametrize("error, code", [
        (GenerationError("g"), 1), (TTSError("t"), 1), (MediaError("m"), 1), (ConfigError("c"), 2),
        (AutismCareError("base"), 1),
    ])
    def test_exit_code_follows_the_error_class(self, monkeypatch, capsys, error, code):
        def boom(**kwargs):
            raise error
        monkeypatch.setattr(cli, "run_pipeline", boom)
        assert run(["generate", "--no-ai"], capsys)[0] == code

    def test_hint_line_is_omitted_when_there_is_no_hint(self, monkeypatch, capsys):
        def boom(**kwargs):
            raise MediaError("ffmpeg 失败")
        monkeypatch.setattr(cli, "run_pipeline", boom)
        _, _, err = run(["generate", "--no-ai"], capsys)
        assert "错误:ffmpeg 失败" in err and "建议" not in err

    def test_debug_mode_re_raises_for_a_full_traceback(self, monkeypatch, capsys):
        monkeypatch.setenv("AUTISMCARE_DEBUG", "1")
        with pytest.raises(ConfigError):
            cli.main(["generate"])

    def test_ctrl_c_exits_130(self, monkeypatch, capsys):
        def interrupted(**kwargs):
            raise KeyboardInterrupt
        monkeypatch.setattr(cli, "run_pipeline", interrupted)
        code, _, err = run(["generate", "--no-ai"], capsys)
        assert code == 130 and "已中断" in err

    def test_unexpected_bugs_are_not_swallowed(self, monkeypatch):
        """只拦截可预期的失败;真正的程序错误要保留 traceback。"""
        def bug(**kwargs):
            raise ZeroDivisionError
        monkeypatch.setattr(cli, "run_pipeline", bug)
        with pytest.raises(ZeroDivisionError):
            cli.main(["generate", "--no-ai"])
