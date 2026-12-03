"""HTML5 小游戏与产物打包(脚本 / 引用 / 使用指南 / 免责声明)。"""

import json
import re

import pytest

from autismcare import game, package
from autismcare.models import TrainingModule
from autismcare.validate import ValidationReport, validate_script, validate_training


def embedded_module(html: str) -> dict:
    """从生成的游戏页面里取回内嵌的模块 JSON(<script type="application/json" id="mod">)。"""
    match = re.search(r'<script type="application/json" id="mod">(.*?)</script>', html, re.S)
    assert match, "游戏页面里找不到内嵌的模块 JSON"
    return json.loads(match.group(1).replace("<\\/", "</"))


class TestGame:
    def test_page_is_self_contained_and_embeds_the_module(self, tmp_path, training):
        out = game.render_game(training, tmp_path / "g" / "game.html")
        html = out.read_text(encoding="utf-8")
        assert html.lstrip().lower().startswith("<!doctype html>")
        assert training.title_zh in html
        assert not re.search(r'(src|href)="https?://', html)          # 不依赖任何外部资源,可离线打开
        assert "__MODULE_JSON__" not in html and "__GAME_TYPE__" not in html and "__TITLE__" not in html
        assert TrainingModule(**embedded_module(html)) == training

    @pytest.mark.parametrize("game_type", ["pack", "story", "sequence", "match"])
    def test_start_mode(self, tmp_path, training, game_type):
        html = game.render_game(training, tmp_path / "game.html", game_type=game_type).read_text(encoding="utf-8")
        assert f'const START = "{game_type}";' in html

    def test_unknown_mode_falls_back_to_the_menu(self, tmp_path, training):
        a = game.render_game(training, tmp_path / "a.html", game_type="chess").read_text(encoding="utf-8")
        b = game.render_game(training, tmp_path / "b.html", game_type="pack").read_text(encoding="utf-8")
        assert a == b

    def test_script_closing_tag_in_content_cannot_break_out_of_the_page(self, tmp_path, training):
        hostile = training.model_copy(update={"intro_zh": "</script><script>alert(1)</script>"})
        html = game.render_game(hostile, tmp_path / "game.html").read_text(encoding="utf-8")
        assert "</script><script>alert(1)" not in html
        assert embedded_module(html)["intro_zh"] == hostile.intro_zh


class TestStoryPackage:
    def test_writes_the_full_bundle(self, tmp_path, story):
        artifacts = package.write_all(story, validate_script(story), tmp_path / "out")
        assert {p.name for p in artifacts.values()} == {
            "script.json", "script.md", "citations.md", "guide.md", "DISCLAIMER.txt"}
        assert all(p.stat().st_size > 0 for p in artifacts.values())

    def test_script_json_round_trips(self, tmp_path, story):
        path = package.write_script_json(story, tmp_path)
        assert type(story)(**json.loads(path.read_text(encoding="utf-8"))) == story

    def test_readable_script_lists_every_scene_bilingually(self, tmp_path, story):
        md = package.write_script_md(story, tmp_path).read_text(encoding="utf-8")
        for scene in story.scenes:
            assert scene.text_zh in md and scene.text_en in md
        assert "需专业审核" in md

    def test_citations_fall_back_to_the_method_defaults(self, tmp_path, story):
        md = package.write_citations_md(story.model_copy(update={"citations_used": []}), tmp_path).read_text("utf-8")
        assert "Gray" in md and "核对" in md

    def test_disclaimer_is_bilingual_and_makes_no_treatment_claim(self, tmp_path):
        text = package.write_disclaimer(tmp_path).read_text(encoding="utf-8")
        assert "【免责声明】" in text and "[Disclaimer]" in text
        assert "不构成医疗建议" in text and "NOT medical advice" in text

    def test_guide_reports_gate_failures(self, tmp_path, story):
        report = ValidationReport()
        report.add_error("第 3 屏命中负面/恐吓用语:'可怕'")
        report.add_warning("场景数偏多")
        guide = package.write_guide(story, report, tmp_path).read_text(encoding="utf-8")
        assert "未通过基础校验" in guide and "可怕" in guide and "场景数偏多" in guide

    def test_guide_for_a_passing_story(self, tmp_path, story):
        guide = package.write_guide(story, validate_script(story), tmp_path).read_text(encoding="utf-8")
        assert "✅ 通过基础校验" in guide and "不替代专业评估" in guide


class TestTrainingPackage:
    def test_writes_the_full_bundle(self, tmp_path, training):
        artifacts = package.write_all_training(training, validate_training(training), tmp_path / "out")
        assert {p.name for p in artifacts.values()} == {
            "module.json", "script.md", "citations.md", "guide.md", "DISCLAIMER.txt"}

    def test_module_json_round_trips(self, tmp_path, training):
        path = package.write_training_json(training, tmp_path)
        assert TrainingModule(**json.loads(path.read_text(encoding="utf-8"))) == training

    def test_readable_script_covers_steps_trials_and_choices(self, tmp_path, training):
        md = package.write_training_md(training, tmp_path).read_text(encoding="utf-8")
        assert training.steps[0].text_zh in md and training.practice_trials[0].prompt_zh in md
        assert training.social_choice.options[0].label_zh in md

    def test_guide_reports_gate_failures(self, tmp_path, training):
        report = ValidationReport()
        report.add_error("练习回合过少")
        guide = package.write_training_guide(training, report, tmp_path).read_text(encoding="utf-8")
        assert "练习回合过少" in guide
