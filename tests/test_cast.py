"""固定角色阵容:同一角色跨页 / 跨视频复现靠的是这些锚点字符串。"""

import pytest

from autismcare import cast


class TestResolve:
    @pytest.mark.parametrize("name", [None, "", "no_such_cast"])
    def test_unknown_or_empty_falls_back_to_the_default_cast(self, name):
        assert cast.resolve(name) is cast.CASTS[cast.DEFAULT_CAST]

    def test_every_cast_only_uses_registered_characters(self):
        for name, conf in cast.CASTS.items():
            roles = [conf["primary"], *conf["others"]]
            assert all(r in cast.CHARACTERS for r in roles if r), name

    @pytest.mark.parametrize("name, expected", [
        ("peer_play", True), ("clinic_visit", True), ("solo_child", False), ("solo_calm", False), ("none", False),
    ])
    def test_has_others_separates_solo_from_peer_themes(self, name, expected):
        assert cast.has_others(name) is expected


class TestAnchorBlocks:
    def test_interaction_page_gets_the_whole_cast_and_scene(self):
        block = cast.anchor_blocks("peer_play")
        assert cast.CHARACTERS["boy_ming"] in block and cast.CHARACTERS["girl_friend"] in block
        assert block.endswith(cast.SCENE_PLAYROOM) and cast._SOLO_HINT not in block

    def test_solo_page_gets_only_the_lead_plus_the_single_child_hint(self):
        """单人页必须强调"只有一个孩子",否则图像模型偶发把主角复制成两个。"""
        block = cast.anchor_blocks("peer_play", with_others=False)
        assert cast.CHARACTERS["girl_friend"] not in block and cast._SOLO_HINT in block

    def test_solo_cast_is_solo_even_on_interaction_pages(self):
        assert cast._SOLO_HINT in cast.anchor_blocks("solo_bathroom")

    def test_scene_can_be_left_out(self):
        assert cast.SCENE_PLAYROOM not in cast.anchor_blocks("peer_play", scene=False)

    def test_none_cast_has_no_anchors(self):
        assert cast.anchor_blocks("none") is None

    def test_scene_of(self):
        assert cast.scene_of("clinic_visit") == cast.SCENE_CLINIC and cast.scene_of("none") is None


class TestAnchorFromRoles:
    def test_two_roles_have_no_solo_hint(self):
        block = cast.anchor_from_roles(["boy_ming", "teacher"], scene=cast.SCENE_CLASSROOM)
        assert cast.CHARACTERS["teacher"] in block and cast._SOLO_HINT not in block

    def test_single_role_gets_the_solo_hint(self):
        assert cast._SOLO_HINT in cast.anchor_from_roles(["boy_ming"])

    def test_empty_roles_keep_only_the_scene(self):
        assert cast.anchor_from_roles([], scene=cast.SCENE_BATHROOM) == cast.SCENE_BATHROOM

    def test_unknown_roles_are_ignored(self):
        assert cast.anchor_from_roles(["ghost"]) is None


class TestAssetPrompts:
    def test_portrait_combines_identity_outfit_and_expression(self):
        prompt = cast.portrait_prompt("boy_ming", "proud", "hoodie", full_body=True)
        assert prompt.startswith("full body of " + cast.IDENTITY["boy_ming"])
        assert cast.OUTFITS["boy_ming"]["hoodie"] in prompt and cast.EXPRESSIONS["proud"] in prompt

    def test_portrait_falls_back_to_default_outfit_and_calm_expression(self):
        prompt = cast.portrait_prompt("girl_friend", "furious", "spacesuit")
        assert cast.OUTFITS["girl_friend"]["default"] in prompt and cast.EXPRESSIONS["calm"] in prompt

    def test_together_prompt_accepts_preset_or_free_action(self):
        assert cast.TOGETHER_ACTIONS["share"] in cast.together_prompt("share")
        assert "building a sandcastle" in cast.together_prompt("building a sandcastle")
