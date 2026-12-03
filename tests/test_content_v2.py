"""内容模型 v2(多语言 i18n 容器)与当前扁平 TrainingModule 之间的桥接。"""

import json

import pytest

from autismcare.content_v2 import I18N, ContentModuleV2, _looks_v2, load_training_any, load_v2
from autismcare.models import TrainingModule

from .conftest import REPO_ROOT

V1 = REPO_ROOT / "scripts" / "naming_feelings.json"
V2 = REPO_ROOT / "scripts" / "naming_feelings.v2.json"


class TestI18N:
    def test_returns_the_requested_language(self):
        assert I18N(zh="你好", en="Hello").get("en") == "Hello"

    def test_missing_language_falls_back_to_chinese(self):
        assert I18N(zh="你好").get("yue") == "你好"

    def test_custom_fallback(self):
        assert I18N(zh="你好", en="Hello").get("yue", fallback="en") == "Hello"

    def test_nothing_available(self):
        assert I18N().get("en") is None


class TestVersionDetection:
    def test_schema_version_marks_v2(self):
        assert _looks_v2({"schema_version": 2})

    def test_i18n_title_marks_v2_even_without_a_version(self):
        assert _looks_v2({"title": {"zh": "x"}})

    def test_flat_module_is_v1(self):
        assert not _looks_v2({"title_zh": "x", "title_en": "y"})


class TestBridge:
    def test_v2_file_downgrades_to_the_same_module_as_its_v1_source(self):
        """同一节课的 v1 与 v2 文件必须给管线完全相同的内容(v2 升级是无损的)。"""
        assert load_training_any(V2).model_dump() == load_training_any(V1).model_dump()

    def test_v1_file_passes_straight_through(self):
        direct = TrainingModule(**json.loads(V1.read_text(encoding="utf-8")))
        assert load_training_any(V1) == direct

    def test_beat_order_matches_the_pipeline_page_sequence(self):
        m = load_v2(V2)
        order = m.beat_order()
        assert order[:2] == ["title", "intro"] and order[-1] == "review"
        assert order[2:2 + len(m.steps)] == [f"step{k}" for k in range(1, len(m.steps) + 1)]
        assert "trial1_prompt" in order and order.index("trial1_prompt") < order.index("trial1_answer")
        assert len(order) == 19 and len(set(order)) == 19

    def test_main_language_slot_can_be_switched(self):
        m = load_v2(V2)
        m.title.yue = "講出感受"
        assert m.to_legacy_dict(lang="yue")["title_zh"] == "講出感受"
        assert m.to_legacy_dict(lang="yue")["title_en"] == m.title.en       # 英文槽固定取 en
        assert m.to_legacy_dict(lang="yue")["intro_zh"] == m.intro.zh       # 未翻译的回退中文

    def test_module_without_social_choice(self):
        data = json.loads(V2.read_text(encoding="utf-8"))
        data["social_choice"] = None
        m = ContentModuleV2(**data)
        assert "social_choice" not in m.to_legacy_dict()
        assert m.to_training_module().social_choice is None
        assert "choice" not in m.beat_order()

    def test_unknown_bookkeeping_keys_are_ignored(self):
        data = json.loads(V2.read_text(encoding="utf-8"))
        data["_future_field"] = {"anything": 1}
        assert ContentModuleV2(**data).method_id == data["method_id"]

    def test_missing_file(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            load_training_any(tmp_path / "nope.json")
