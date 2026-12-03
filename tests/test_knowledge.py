"""循证知识库(knowledge/*.yaml)的完整性:生成器依赖的引用、方法、技能区彼此对得上。

这些是"数据回归测试":有人编辑 YAML 时,断掉的引用 / 不存在的方法 id 会在 CI 里被拦下。
"""

import pytest

from autismcare import knowledge as K

DOMAINS = K.list_skill_domains()
REGISTRY_IDS = {m["id"] for m in K.load_registry()["methods"]}
METHOD_FILES = sorted(p.stem for p in (K.KNOWLEDGE_DIR / "methods").glob("*.yaml") if p.stem != "_registry")


def test_twelve_skill_domains_are_present():
    assert len(DOMAINS) == 12
    assert {"emotional_regulation", "social_interaction", "daily_living_behavior"} <= set(DOMAINS)


@pytest.mark.parametrize("method_id", METHOD_FILES)
def test_method_file_cites_only_known_references(method_id):
    method = K.load_method(method_id)
    known = K.load_citations()
    missing = [c for c in method.get("citations", []) if c not in known]
    assert not missing, f"{method_id} 引用了 citations.yaml 里没有的条目:{missing}"


@pytest.mark.parametrize("domain_id", DOMAINS)
def test_skill_domain_structure_and_references(domain_id):
    domain = K.load_skill_domain(domain_id)
    known = K.load_citations()
    areas = domain.get("skill_areas") or []
    assert domain.get("name_zh") and areas, f"{domain_id} 缺少名称或技能区"

    ids = [a.get("id") for a in areas]
    assert all(ids) and len(ids) == len(set(ids)), f"{domain_id} 的技能区 id 缺失或重复"

    for area in areas:
        for cid in area.get("citations", []) or []:
            assert cid in known, f"{domain_id}/{area['id']} 引用了未知文献 {cid}"
        for target in area.get("targets", []) or []:
            for mid in target.get("methods", []) or []:
                assert mid in REGISTRY_IDS, f"{domain_id}/{area['id']} 用了方法总表里没有的方法 {mid}"


def test_skill_area_ids_shared_by_several_domains_are_known():
    """技能区 id 只在领域内唯一。跨领域同名者必须显式登记在这里,
    并且生成器会要求用 --domain 消歧(见 test_generate.py)——新增重名时这条测试会提醒。"""
    owners: dict[str, list[str]] = {}
    for d in DOMAINS:
        for area in K.load_skill_domain(d).get("skill_areas", []):
            owners.setdefault(area["id"], []).append(d)
    shared = {area_id: ds for area_id, ds in owners.items() if len(ds) > 1}
    assert shared == {
        "self_monitoring": ["cognitive_flexibility", "emotional_regulation"],
        "task_completion": ["daily_living_behavior", "prevocational"],
        "transitions": ["cognitive_flexibility", "school_readiness"],
    }
    assert K.domains_with_skill_area("self_monitoring") == shared["self_monitoring"]
    assert K.domains_with_skill_area("regulation_strategies") == ["emotional_regulation"]
    assert K.domains_with_skill_area("no_such_area") == []


def test_generator_ready_training_methods_all_have_rule_files():
    """标了 generator_ready 的训练方法必须有规则文件,否则生成时 load_method 会找不到。"""
    for mid, meta in K.generator_ready_methods().items():
        if meta.get("content_type") == "training_module":
            assert mid in METHOD_FILES, f"{mid} 标记为可生成,但缺少 methods/{mid}.yaml"


def test_safety_rules_expose_what_the_validator_reads():
    rules = K.load_safety_rules()
    assert rules["lint"]["min_descriptive_per_directive"] >= 2
    assert rules["banned_words"]["zh"] and rules["banned_words"]["en"]
    assert rules["disclaimer"]["zh"].strip() and rules["disclaimer"]["en"].strip()


def test_load_method_missing_file_names_the_path():
    with pytest.raises(FileNotFoundError, match="no_such_method"):
        K.load_method("no_such_method")


class TestSkillLookup:
    def test_find_skill_area_returns_its_domain(self):
        domain_id, area = K.find_skill_area("regulation_strategies")
        assert domain_id == "emotional_regulation" and area["id"] == "regulation_strategies"

    def test_find_skill_area_unknown(self):
        assert K.find_skill_area("no_such_area") == (None, None)

    def test_get_skill_area_unknown_in_known_domain(self):
        assert K.get_skill_area("emotional_regulation", "no_such_area") is None

    def test_methods_for_skill_dedupes_in_order(self):
        by_area = K.methods_for_skill("emotional_regulation")
        methods = by_area["regulation_strategies"]
        assert methods[0] == "visual_supports" and len(methods) == len(set(methods))


class TestPickMethod:
    def test_prefers_method_specific_generator_over_generic_video_modeling(self):
        area = {"targets": [{"methods": ["video_modeling", "cognitive_behavioral"]}]}
        assert K.pick_method_for_area(area) == "cognitive_behavioral"

    def test_skips_methods_that_are_not_generator_ready(self):
        area = {"targets": [{"methods": ["self_management", "video_modeling"]}]}
        assert K.pick_method_for_area(area) == "video_modeling"

    def test_skips_methods_of_another_content_type(self):
        # social_narratives 可生成,但内容类型是社交故事,不能拿来生成训练模块
        area = {"targets": [{"methods": ["social_narratives"]}]}
        assert K.pick_method_for_area(area) == "video_modeling"

    def test_falls_back_to_default_when_nothing_recommended(self):
        assert K.pick_method_for_area({"targets": []}, default="task_analysis") == "task_analysis"


class TestCitationText:
    def test_known_citation_renders_author_year_title(self):
        cid = "gray_garand_1993"
        entry = K.load_citations()[cid]
        text = K.citation_text(cid)
        assert str(entry["year"]) in text and entry["title"] in text

    def test_entries_needing_verification_are_flagged(self):
        flagged = [cid for cid, c in K.load_citations().items() if c.get("verify")]
        assert flagged, "预期至少有一条待核对引用"
        assert "需核对原文" in K.citation_text(flagged[0])

    def test_unknown_citation_is_marked_not_dropped(self):
        assert K.citation_text("nope_2099") == "[未知引用:nope_2099]"
