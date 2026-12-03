"""画面层:每一种页面都能渲染成标准 1280x720 幻灯;中文换行遵守避头规则。"""

import pytest
from PIL import Image, ImageDraw

from autismcare import render
from autismcare.models import VisualCard

SIZE = (render.W, render.H)


def size_of(path):
    with Image.open(path) as im:
        return im.size


@pytest.fixture
def draw():
    return ImageDraw.Draw(Image.new("RGB", SIZE))


@pytest.fixture
def font():
    return render._load_font(render._CJK_FONTS, 40)


class TestWrapText:
    def test_short_text_stays_on_one_line(self, draw, font):
        assert render.wrap_text(draw, "Hi", font, 1000) == ["Hi"]

    def test_every_line_fits_the_width(self, draw, font):
        text = "I can take a slow breath and count to three before I answer my friend."
        lines = render.wrap_text(draw, text, font, 300)
        assert len(lines) > 1 and " ".join(lines) == text
        assert all(draw.textlength(line, font=font) <= 300 for line in lines)

    def test_unbroken_cjk_text_is_split_by_character_without_losing_any(self, draw, font):
        text = "我可以慢慢地吸一口气然后数到三再回答我的朋友" * 2
        # 宽度取文本实测宽度的 1/3:没有中文字体的机器(如 GitHub 的 Ubuntu 镜像)上,
        # 回退字体量出的宽度小得多,固定像素宽度会让这段文字根本不需要换行。
        width = draw.textlength(text, font=font) / 3
        lines = render.wrap_text(draw, text, font, width)
        assert len(lines) >= 3 and "".join(lines) == text
        assert all(draw.textlength(line, font=font) <= width for line in lines)

    def test_explicit_newlines_are_kept(self, draw, font):
        assert render.wrap_text(draw, "第一行\n第二行", font, 1000) == ["第一行", "第二行"]

    def test_leading_punctuation_moves_back_to_the_previous_line(self):
        """避头:标点不出现在行首。"""
        assert render._fix_leading_punct(["我吸一口气", ",然后数到三", "。"]) == ["我吸一口气,", "然后数到三。"]


class TestFontFallback:
    def test_missing_fonts_fall_back_to_the_default_font(self, monkeypatch, tmp_path, story):
        """没有任何中文字体的机器(如精简的 CI 镜像)也不能崩溃。"""
        monkeypatch.setattr(render, "_CJK_FONTS", ["/nonexistent/font.ttc"])
        monkeypatch.setattr(render, "_CJK_BOLD", ["/nonexistent/bold.ttc"])
        monkeypatch.setattr(render, "_EMOJI_FONTS", ["/nonexistent/emoji.ttf"])
        assert size_of(render.render_title(story, tmp_path / "t.png")) == SIZE
        assert size_of(render.render_scene(story.scenes[0], 7, tmp_path / "s.png")) == SIZE
        card = VisualCard(kind="step", title_zh="先停一停", title_en="Stop first", caption_zh="慢慢吸气", icon="🛑")
        assert render.render_card(card, tmp_path / "c.png").stat().st_size > 0

    def test_unreadable_emoji_font_is_ignored(self, monkeypatch, tmp_path):
        broken = tmp_path / "emoji.ttf"
        broken.write_bytes(b"not a font")
        monkeypatch.setattr(render, "_EMOJI_FONTS", [str(broken)])
        assert render._emoji_font(64) is None


class TestStorySlides:
    def test_title_scene_and_closing(self, tmp_path, story):
        paths = [render.render_title(story, tmp_path / "title.png"),
                 render.render_closing(tmp_path / "closing.png")]
        paths += [render.render_scene(s, len(story.scenes), tmp_path / f"{s.index}.png") for s in story.scenes]
        assert all(size_of(p) == SIZE for p in paths)

    def test_slides_use_the_low_stimulation_background(self, tmp_path, story):
        with Image.open(render.render_scene(story.scenes[0], 7, tmp_path / "s.png")) as im:
            assert im.getpixel((5, 400)) == render.BG and im.getpixel((5, 4)) == render.ACCENT


class TestTrainingSlides:
    def test_every_training_page_type_renders(self, tmp_path, training):
        trial, sc = training.practice_trials[0], training.social_choice
        paths = [
            render.render_training_title(training, tmp_path / "title.png"),
            render.render_training_intro(training, tmp_path / "intro.png"),
            render.render_training_step(training.steps[0], 1, len(training.steps), tmp_path / "step.png"),
            render.render_practice_prompt(trial, tmp_path / "prompt.png"),
            render.render_practice_answer(trial, tmp_path / "answer.png"),
            render.render_practice_reinforce(trial, tmp_path / "reinforce.png"),
            render.render_choice_scenario(sc, tmp_path / "choice.png"),
            render.render_choice_outcome("A", sc.options[0], tmp_path / "outcome.png"),
            render.render_training_review(training, tmp_path / "review.png"),
        ]
        assert all(size_of(p) == SIZE for p in paths)

    @pytest.mark.parametrize("kind", ["step", "emotion", "choice", "schedule", "reminder", "unknown_kind"])
    def test_printable_cards(self, tmp_path, kind):
        card = VisualCard(kind=kind, title_zh="先停一停", title_en="Stop first", caption_zh="慢慢吸气", icon="🛑")
        with Image.open(render.render_card(card, tmp_path / "card.png")) as im:
            assert im.width > 0 and im.height > 0


class TestIllustratedPages:
    @pytest.fixture
    def illustration(self, tmp_path):
        path = tmp_path / "illus.png"
        Image.new("RGB", (1024, 768), (200, 220, 240)).save(path)   # 图像服务返回的是 4:3
        return path

    def test_illustration_is_cover_fitted_to_the_canvas(self, tmp_path, illustration):
        out = render.render_illustrated(illustration, "我先停一停。", "I stop first.", tmp_path / "o" / "page.png",
                                        note="⏳ 轮到你")
        assert size_of(out) == SIZE

    def test_caption_band_only_covers_the_bottom(self, tmp_path, illustration):
        out = render.render_illustrated(illustration, "我先停一停。", "I stop first.", tmp_path / "page.png")
        with Image.open(out) as im:
            assert im.getpixel((640, 100)) == (200, 220, 240)       # 画面上方未被遮挡
            assert im.getpixel((640, 700)) != (200, 220, 240)       # 底部有字幕带

    def test_base_frame_carries_no_caption(self, tmp_path, illustration):
        """无字底帧供多语言复用:除了顶部色条,应与插画本身一致。"""
        with Image.open(render.render_base_frame(illustration, tmp_path / "base.png")) as im:
            assert im.size == SIZE
            assert im.getpixel((640, 700)) == (200, 220, 240) and im.getpixel((640, 3)) == render.ACCENT

    def test_cover_fit_handles_portrait_sources(self):
        assert render._cover_fit(Image.new("RGB", (300, 900)), *SIZE).size == SIZE
