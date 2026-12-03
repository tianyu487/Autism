"""命令行入口。

用法示例:
  python -m autismcare generate --config config/example_story.yaml
  python -m autismcare generate --config config/example_story.yaml --no-ai   # 免密钥,验证媒体管线
  python -m autismcare generate --situation "第一天上幼儿园" --name 乐乐 --age 5
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import yaml
from pydantic import ValidationError

try:
    from dotenv import load_dotenv
    load_dotenv()  # 读取 .env 中的 ANTHROPIC_API_KEY 等
except Exception:
    pass

from .errors import AutismCareError, ConfigError
from .models import StorySpec, TrainingSpec
from .pipeline import (
    load_script_json, load_training_json, run_game_pipeline, run_pipeline,
    run_training_pipeline,
)


# ---------------------------------------------------------------------------
# 输入加载:把"文件不存在 / 格式错误 / 字段不合规"统一转成 ConfigError
# ---------------------------------------------------------------------------
def _format_validation(e: ValidationError, limit: int = 8) -> str:
    """把 pydantic 的校验错误压成"字段路径: 问题"的几行。"""
    lines = [f"  - {'.'.join(str(p) for p in err['loc']) or '(根)'}: {err['msg']}"
             for err in e.errors()[:limit]]
    more = e.error_count() - limit
    if more > 0:
        lines.append(f"  …另有 {more} 处")
    return "\n".join(lines)


def _read_yaml_config(path: str) -> dict:
    """读取输入 YAML;任何问题都转成带路径的 ConfigError。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except FileNotFoundError as e:
        raise ConfigError(f"找不到配置文件:{path}",
                          hint="检查 --config 路径;示例见 config/example_story.yaml。") from e
    except OSError as e:
        raise ConfigError(f"无法读取配置文件 {path}:{e}") from e
    except UnicodeDecodeError as e:
        raise ConfigError(f"配置文件 {path} 不是 UTF-8 编码。",
                          hint="请另存为 UTF-8 后重试。") from e
    except yaml.YAMLError as e:
        raise ConfigError(f"配置文件 {path} 不是合法 YAML:{e}",
                          hint="检查缩进与冒号后的空格。") from e
    if not isinstance(data, dict):
        raise ConfigError(f"配置文件 {path} 的顶层应为键值映射,实际是 {type(data).__name__}。")
    return data


def _build_spec(cls, data: dict, source: str):
    """用输入数据构造规格模型;字段不合规时指出是哪个字段。"""
    try:
        return cls(**data)
    except ValidationError as e:
        raise ConfigError(f"{source}的字段不合规:\n{_format_validation(e)}") from e


def _load_content(loader, path: str, what: str):
    """载入 --script 指定的脚本 / 模块 JSON;任何问题都转成带路径的 ConfigError。"""
    try:
        return loader(path)
    except FileNotFoundError as e:
        raise ConfigError(f"找不到{what}文件:{path}", hint="检查 --script 路径。") from e
    except UnicodeDecodeError as e:
        raise ConfigError(f"{what}文件 {path} 不是 UTF-8 编码。",
                          hint="请另存为 UTF-8 后重试。") from e
    except json.JSONDecodeError as e:
        raise ConfigError(
            f"{what}文件 {path} 不是合法 JSON(第 {e.lineno} 行第 {e.colno} 列:{e.msg})。",
            hint="常见原因:多了尾随逗号、用了中文引号、漏了括号。") from e
    except ValidationError as e:
        raise ConfigError(
            f"{what}文件 {path} 的结构不合规:\n{_format_validation(e)}",
            hint="字段定义见 autismcare/models.py。") from e
    except OSError as e:
        raise ConfigError(f"无法读取{what}文件 {path}:{e}") from e


def _load_spec_optional(args) -> StorySpec | None:
    """尽力构造 StorySpec;缺少 situation 时返回 None(留给 --script / --no-ai 模式)。"""
    data: dict = {}
    if args.config:
        data = _read_yaml_config(args.config)
    if args.situation:
        data["situation"] = args.situation
    if args.name:
        data["child_name"] = args.name
    if args.age is not None:
        data["age"] = args.age
    if args.goal:
        data["goal"] = args.goal
    if args.slug:
        data["project_slug"] = args.slug
    if not data.get("situation"):
        return None
    return _build_spec(StorySpec, data, "社交故事输入")


def cmd_generate(args) -> int:
    if args.tts:
        os.environ["AUTISMCARE_TTS"] = args.tts
    if args.zh_voice:
        os.environ["AUTISMCARE_ZH_VOICE"] = args.zh_voice
    if args.zh_style:
        os.environ["AUTISMCARE_AZURE_STYLE"] = args.zh_style

    spec = _load_spec_optional(args)
    script = _load_content(load_script_json, args.script, "脚本") if args.script else None

    if script is None and not args.no_ai and spec is None:
        raise ConfigError(
            "缺少输入:请提供以下之一 —— situation(--config/--situation)、"
            "--script <script.json>、或 --no-ai。"
        )

    result = run_pipeline(
        spec=spec,
        script=script,
        out_root=Path(args.out),
        no_ai=args.no_ai,
        keep_temp=args.keep_temp,
        model=args.model,
        slug=args.slug,
        narrate_english=args.en_audio,
    )
    print("\n=== 完成 ===")
    print(f"输出目录:{result['out_dir']}")
    print(f"成品视频:{result['final_mp4']}")
    print(f"通过校验:{result['passed']} | 需专业审核:{result['review_required']}")
    if not result["passed"]:
        print("⚠️ 未通过基础校验:视频已标记为草稿,请查看 guide.md 修正后再使用。")
    print("产物包含:script.json / script.md / citations.md / guide.md / DISCLAIMER.txt / scenes/")
    return 0


def _apply_tts_env(args) -> None:
    if getattr(args, "tts", None):
        os.environ["AUTISMCARE_TTS"] = args.tts
    if getattr(args, "zh_voice", None):
        os.environ["AUTISMCARE_ZH_VOICE"] = args.zh_voice
    if getattr(args, "zh_style", None):
        os.environ["AUTISMCARE_AZURE_STYLE"] = args.zh_style


def _print_skills() -> None:
    from . import knowledge as K
    print("可用技能领域与技能区(用 --skill-area <id>):\n")
    for d in K.list_skill_domains():
        dom = K.load_skill_domain(d)
        print(f"# 领域 {d}:{dom.get('name_zh','')} / {dom.get('name_en','')}")
        for a in dom.get("skill_areas", []) or []:
            print(f"    {a.get('id'):24s} {a.get('name_zh','')}")
        print()


def _load_training_spec_optional(args) -> TrainingSpec | None:
    """尽力构造 TrainingSpec;缺少 skill_target 时返回 None(留给 --script / --no-ai)。"""
    data: dict = {}
    if args.config:
        data = _read_yaml_config(args.config)
    if args.skill:
        data["skill_target"] = args.skill
    if getattr(args, "method", None):
        data["method_id"] = args.method
    if getattr(args, "domain", None):
        data["skill_domain"] = args.domain
    if getattr(args, "skill_area", None):
        data["skill_area"] = args.skill_area
    if args.name:
        data["child_name"] = args.name
    if args.age is not None:
        data["age"] = args.age
    if args.goal:
        data["goal"] = args.goal
    if args.interests:
        data["interests"] = [x for x in re.split(r"[,、,\s]+", args.interests) if x]
    if args.slug:
        data["project_slug"] = args.slug
    if not (data.get("skill_target") or data.get("skill_area")):
        return None
    return _build_spec(TrainingSpec, data, "训练模块输入")


def cmd_train(args) -> int:
    if getattr(args, "list_skills", False):
        _print_skills()
        print("示例:python -m autismcare train --skill-area regulation_strategies --name 乐乐 --age 6")
        return 0

    _apply_tts_env(args)

    spec = _load_training_spec_optional(args)
    module = _load_content(load_training_json, args.script, "训练模块") if args.script else None

    if module is None and not args.no_ai and spec is None:
        raise ConfigError(
            "缺少输入:请提供以下之一 —— 训练技能(--config/--skill)、"
            "--script <module.json>、或 --no-ai。"
        )

    result = run_training_pipeline(
        spec=spec,
        module=module,
        out_root=Path(args.out),
        no_ai=args.no_ai,
        keep_temp=args.keep_temp,
        model=args.model,
        slug=args.slug,
        narrate_english=args.en_audio,
        scenes_only=getattr(args, "scenes_only", False),
        reuse_scenes=getattr(args, "reuse_scenes", False),
    )
    print("\n=== 完成 ===")
    print(f"输出目录:{result['out_dir']}")
    if getattr(args, "scenes_only", False):
        print(f"场景插画:{result['n_scenes']} 页 → {result['scenes_dir']}(仅出图,未配音/未合成)")
        print(f"通过校验:{result['passed']} | 需专业审核:{result['review_required']}")
        print("审图满意后,用相同 --slug 再跑一次(去掉 --scenes-only)即可续做配音+合成,不重复出图。")
        return 0
    print(f"训练视频:{result['final_mp4']}")
    print(f"配套图片:{result['n_cards']} 张 → {result['images_dir']}")
    print(f"通过校验:{result['passed']} | 需专业审核:{result['review_required']}")
    if not result["passed"]:
        print("⚠️ 未通过基础校验:视频已标记为草稿,请查看 guide.md 修正后再使用。")
    print("产物包含:module.json / script.md / citations.md / guide.md / DISCLAIMER.txt / scenes/ / images/")
    return 0


def cmd_game(args) -> int:
    if getattr(args, "list_skills", False):
        _print_skills()
        print("示例:python -m autismcare game --skill-area regulation_strategies --name 乐乐 --age 6")
        return 0

    spec = _load_training_spec_optional(args)
    module = _load_content(load_training_json, args.script, "训练模块") if args.script else None

    if module is None and not args.no_ai and spec is None:
        raise ConfigError(
            "缺少输入:请提供以下之一 —— 训练技能(--config/--skill 或 --skill-area)、"
            "--script <module.json>、或 --no-ai。"
        )

    result = run_game_pipeline(
        spec=spec,
        module=module,
        out_root=Path(args.out),
        no_ai=args.no_ai,
        keep_temp=args.keep_temp,
        model=args.model,
        slug=args.slug,
        game_type=args.game_type,
    )
    print("\n=== 完成 ===")
    print(f"输出目录:{result['out_dir']}")
    print(f"小游戏:{result['game_html']}(用浏览器打开)")
    print(f"配套图片:{result['n_cards']} 张 → {result['images_dir']}")
    print(f"通过校验:{result['passed']} | 需专业审核:{result['review_required']}")
    if not result["passed"]:
        print("⚠️ 未通过基础校验:游戏已标记为草稿,请查看 guide.md 修正后再使用。")
    print("产物包含:game.html / module.json / script.md / citations.md / guide.md / DISCLAIMER.txt / images/")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="autismcare",
        description="面向自闭症儿童的循证疗愈内容生成器(社交故事 → 中英双语成品视频)。",
    )
    sub = p.add_subparsers(dest="command", required=True)

    g = sub.add_parser("generate", help="生成一份社交故事的双语成品视频与产物包")
    g.add_argument("--config", help="输入 YAML(如 config/example_story.yaml)")
    g.add_argument("--script", help="直接用已生成的 script.json(跳过 API;Claude Code 现场生成用)")
    g.add_argument("--situation", help="目标场景/情境(覆盖配置)")
    g.add_argument("--name", help="孩子名字(覆盖配置)")
    g.add_argument("--age", type=int, help="年龄(覆盖配置)")
    g.add_argument("--goal", help="学习目标(覆盖配置)")
    g.add_argument("--slug", help="输出文件夹名(覆盖配置)")
    g.add_argument("--out", default="output", help="输出根目录(默认 output)")
    g.add_argument("--model", help="覆盖生成用的 Claude 模型(默认 claude-opus-4-8)")
    g.add_argument("--no-ai", action="store_true",
                   help="不调用 Claude,用内置样例脚本跑通媒体管线(免密钥/离线)")
    g.add_argument("--keep-temp", action="store_true", help="保留 _work 临时音频/片段")
    g.add_argument("--en-audio", action="store_true",
                   help="同时朗读英文旁白(默认只读中文,英文仅作画面字幕)")
    g.add_argument("--zh-voice", help="中文配音语音(如 zh-CN-XiaoyiNeural);默认 zh-CN-XiaoxiaoNeural")
    g.add_argument("--tts", choices=["edge", "azure"], help="配音后端(默认 edge;azure 更自然,需密钥)")
    g.add_argument("--zh-style", help="Azure 情感风格(gentle 温柔 / affectionate 亲切 / calm / cheerful)")
    g.set_defaults(func=cmd_generate)

    # ---- 训练模块:视频即康复训练(视频示范 + 练习回合 + 社交选择 + 图片卡)----
    t = sub.add_parser("train", help="生成一个「训练模块」:能练到技能的双语视频课程 + 可打印图片卡")
    t.add_argument("--config", help="输入 YAML(含 skill_target 等)")
    t.add_argument("--script", help="直接用已生成的 module.json(跳过 API)")
    t.add_argument("--skill", help="要训练的具体、可观察的目标行为/技能")
    t.add_argument("--method", help="循证方法 id(默认 video_modeling;可选 cognitive_behavioral / social_skills_training,见 methods/_registry.yaml)")
    t.add_argument("--domain", help="技能领域库 id(如 emotional_regulation / social_interaction)")
    t.add_argument("--skill-area", help="技能区 id(如 regulation_strategies);据此自动带出发展序列目标 + 推荐方法 + 引用")
    t.add_argument("--list-skills", action="store_true", help="列出可用的技能领域与技能区后退出")
    t.add_argument("--scenes-only", action="store_true",
                   help="只渲染场景插画后停下(先审图);满意后用相同 --slug 再跑即续做配音+合成,不重复出图")
    t.add_argument("--reuse-scenes", action="store_true",
                   help="已存在的 scenes/NN 页原样复用、绝不重绘(保留人工手改的成品页),只对缺失页出图,再合成视频")
    t.add_argument("--name", help="孩子名字")
    t.add_argument("--age", type=int, help="年龄")
    t.add_argument("--goal", help="可测量的训练目标(可留空由 AI 拟定)")
    t.add_argument("--interests", help="孩子兴趣,逗号分隔(如 恐龙,小汽车)")
    t.add_argument("--slug", help="输出文件夹名(覆盖配置)")
    t.add_argument("--out", default="output", help="输出根目录(默认 output)")
    t.add_argument("--model", help="覆盖生成用的 Claude 模型(默认 claude-opus-4-8)")
    t.add_argument("--no-ai", action="store_true",
                   help="不调用 Claude,用内置训练样例跑通媒体管线(免密钥/离线)")
    t.add_argument("--keep-temp", action="store_true", help="保留 _work 临时音频/片段")
    t.add_argument("--en-audio", action="store_true",
                   help="同时朗读英文旁白(默认只读中文,英文仅作画面字幕)")
    t.add_argument("--zh-voice", help="中文配音语音(如 zh-CN-XiaoyiNeural)")
    t.add_argument("--tts", choices=["edge", "azure"], help="配音后端(默认 edge;azure 更自然,需密钥)")
    t.add_argument("--zh-style", help="Azure 情感风格(gentle / affectionate / calm / cheerful)")
    t.set_defaults(func=cmd_train)

    # ---- 互动小游戏:读同一份训练模块,输出可点击的 HTML5 网页游戏 ----
    gm = sub.add_parser("game", help="生成一个「互动小游戏」:可点击的 HTML5 网页游戏(读同一份训练模块)")
    gm.add_argument("--config", help="输入 YAML(含 skill_target 等)")
    gm.add_argument("--script", help="直接用已生成的 module.json(跳过 API)")
    gm.add_argument("--skill", help="要训练的具体、可观察的目标行为/技能")
    gm.add_argument("--method", help="循证方法 id(见 methods/_registry.yaml)")
    gm.add_argument("--domain", help="技能领域库 id(如 emotional_regulation / social_interaction)")
    gm.add_argument("--skill-area", help="技能区 id;据此自动带出发展序列目标 + 推荐方法")
    gm.add_argument("--game-type", choices=["pack", "story", "sequence", "match"], default="pack",
                    help="玩法:pack 首页选(默认)/ story 听故事 / sequence 排顺序 / match 配一配")
    gm.add_argument("--list-skills", action="store_true", help="列出可用的技能领域与技能区后退出")
    gm.add_argument("--name", help="孩子名字")
    gm.add_argument("--age", type=int, help="年龄")
    gm.add_argument("--goal", help="可测量的训练目标(可留空由 AI 拟定)")
    gm.add_argument("--interests", help="孩子兴趣,逗号分隔(如 恐龙,小汽车)")
    gm.add_argument("--slug", help="输出文件夹名")
    gm.add_argument("--out", default="output", help="输出根目录(默认 output)")
    gm.add_argument("--model", help="覆盖生成用的 Claude 模型(默认 claude-opus-4-8)")
    gm.add_argument("--no-ai", action="store_true",
                    help="不调用 Claude,用内置训练样例跑通(免密钥/离线)")
    gm.add_argument("--keep-temp", action="store_true", help="保留临时文件")
    gm.set_defaults(func=cmd_game)

    return p


def run_guarded(func, *args) -> int:
    """执行一个命令函数,把可预期的失败变成"一句原因 + 一句建议 + 退出码"。

    退出码:0 成功;1 运行期失败(外部服务 / ffmpeg);2 输入或配置有误;130 用户中断。
    设置 AUTISMCARE_DEBUG=1 时原样抛出,便于看完整 traceback。
    """
    try:
        return func(*args)
    except AutismCareError as e:
        if os.environ.get("AUTISMCARE_DEBUG"):
            raise
        print(f"\n错误:{e}", file=sys.stderr)
        if e.hint:
            print(f"建议:{e.hint}", file=sys.stderr)
        return e.exit_code
    except KeyboardInterrupt:
        print("\n已中断。已生成的中间产物保留在输出目录里,重跑会复用缓存的插画。", file=sys.stderr)
        return 130


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_guarded(args.func, args)


if __name__ == "__main__":
    sys.exit(main())
