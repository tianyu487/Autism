"""仓库自带的课程内容(config/*.json、scripts/*.json、phase0/*.v2.json)必须始终能加载并通过门禁。

编辑课程 JSON 时最容易出的错(漏字段、误写黑名单用语、引用了不存在的角色 / 文献)都在这里被拦下。
"""

import json

import pytest

from autismcare import cast, knowledge as K
from autismcare.pipeline import load_script_json, load_training_json
from autismcare.validate import validate_script, validate_training

from .conftest import REPO_ROOT


def _content_files():
    files = sorted([*REPO_ROOT.glob("config/*.json"), *REPO_ROOT.glob("scripts/*.json"),
                    REPO_ROOT / "phase0" / "naming_feelings.v2.json"])
    return [pytest.param(p, id=str(p.relative_to(REPO_ROOT)).replace("\\", "/")) for p in files]


def _is_story(path) -> bool:
    return "scenes" in json.loads(path.read_text(encoding="utf-8"))


def test_library_is_not_empty():
    assert len(_content_files()) >= 19


@pytest.mark.parametrize("path", _content_files())
def test_content_loads_and_passes_the_safety_gate(path):
    if _is_story(path):
        report = validate_script(load_script_json(path))
    else:
        report = validate_training(load_training_json(path))
    assert report.passed, f"{path.name} 未通过门禁:{report.errors}"


@pytest.mark.parametrize("path", _content_files())
def test_content_references_resolve(path):
    """引用 id 都在文献库里;阵容与逐页指定的角色都是 cast.py 里登记过的。"""
    content = load_script_json(path) if _is_story(path) else load_training_json(path)

    known = K.load_citations()
    assert [c for c in content.citations_used if c not in known] == []

    if _is_story(path):
        return
    assert content.cast in cast.CASTS, f"未知阵容 {content.cast}"
    for page, visual in content.page_visuals.items():
        for role in visual.roles or []:
            assert role in cast.CHARACTERS, f"{page} 指定了未知角色 {role}"


def _training_files():
    return [p for p in _content_files() if not _is_story(p.values[0])]


@pytest.mark.parametrize("path", _training_files())
def test_page_visual_keys_name_real_pages(path):
    """page_visuals 的键必须是管线真的会生成的页名,否则覆盖会被静默忽略。"""
    module = load_training_json(path)
    pages = {"title", "intro", "review"}
    pages |= {f"step{k}" for k in range(1, len(module.steps) + 1)}
    for t in module.practice_trials:
        pages |= {f"trial{t.index}_{part}" for part in ("prompt", "answer", "reinforce")}
    if module.social_choice:
        pages |= {"choice"} | {f"choice_{'ABCD'[k]}" for k in range(len(module.social_choice.options))}
    assert set(module.page_visuals) <= pages, f"多余的页名:{set(module.page_visuals) - pages}"
