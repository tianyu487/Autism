# 循证疗愈内容生成器 · autismcare

[![CI](https://github.com/tianyu487/Autism/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/tianyu487/Autism/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue)

面向自闭症儿童的**循证**心理疗愈内容生成器(MVP)。
第一条竖线已打通:**一个目标场景 → Claude 依据「社交故事(Social Stories™)」循证规则生成中英双语脚本 → edge-tts 双语配音 → 程序化生成低刺激幻灯 → ffmpeg 合成中英双语成品 mp4 → 打包(脚本 / 引用 / 使用指南 / 免责声明)**。

> ⚠️ **重要免责**:本工具产出为**辅助 / 教育工具**,不构成医疗建议,**不替代专业评估、诊断或治疗**,不做任何“治愈 / 疗效”承诺。所有产物默认标记为**需专业人员审核的草稿**;面向家庭售卖前必须经特教老师 / 康复师审核并按孩子实际情况调整。

---

## 特性

- **循证骨架 + AI 填充**:方法规则、句型基本比、引用来源在 `knowledge/` 中结构化管理,注入 Claude 作为硬约束。
- **中英双语**:屏幕文字中英双语;**默认只朗读中文旁白,英文仅作画面字幕**(加 `--en-audio` 可同时朗读英文)。
- **感官友好画面**:程序化生成的低刺激、柔和配色、大字清晰、布局一致、带进度指示的幻灯(比 AI 花哨插图更循证、更稳定)。
- **免密钥兜底**:配音用免费 edge-tts;视频用 `imageio-ffmpeg` 自带二进制;`--no-ai` 可在无 Claude 密钥时跑通整条媒体管线。
- **安全门禁**:自动校验句型配比、第一人称、正向 / 字面表达,拦截恐吓 / 负面用语;每份产物附中英免责声明与引用。

## 安装

```bash
pip install -r requirements.txt
```

- Python 3.10+;Windows 已内置中文字体(微软雅黑)与彩色 emoji 字体(Segoe UI Emoji)。
- 跨平台建议额外安装 **Noto Sans SC** 放到 `assets/fonts/`,保证中文渲染。
- **无需**手动安装系统 ffmpeg(`imageio-ffmpeg` 自带静态二进制);若已装系统 ffmpeg 会优先使用。

## 配置密钥

复制 `.env.example` 为 `.env`,填入 Anthropic API 密钥:

```
ANTHROPIC_API_KEY=sk-ant-xxxx
# 可选:AUTISMCARE_MODEL=claude-opus-4-8   # 默认 claude-opus-4-8
```

## 用法

```bash
# 用配置文件(推荐)
python -m autismcare generate --config config/example_story.yaml

# 免密钥 / 离线,用内置样例脚本跑通媒体管线(验证画面+配音+合成)
python -m autismcare generate --config config/example_story.yaml --no-ai

# 直接用命令行参数
python -m autismcare generate --situation "第一天上幼儿园" --name 乐乐 --age 5
```

常用参数:`--out`(输出根目录,默认 `output`)、`--model`、`--slug`、`--keep-temp`、`--en-audio`(同时朗读英文)。

### 无 API 的用法(推荐:Claude Code 现场生成 → `--script`)

不想用付费 API 时,让 Claude(如本 Claude Code 会话)按 `knowledge/` 的循证规则直接生成一份脚本 `scripts/xxx.json`,再喂给管线,**全程免费、离线合成**:

```bash
python -m autismcare generate --script scripts/lele_dentist.json --slug lele_dentist
```

- `script.json` 的结构见 `autismcare/models.py` 的 `StoryScript`(标题、学习目标、场景数组、引用、复核标记)。
- 生成前建议先过一遍安全门禁:`validate_script()` 会校验句型基本比、第一人称、正向/字面表达。
- 也可手动编辑 `scripts/xxx.json` 里的任意句子,重跑同一命令即可更新视频。

### 另外两种内容类型:训练模块与互动小游戏

`generate` 产出社交故事视频;`train` 和 `game` 读同一份「训练模块」(示范步骤 + 练习回合 + 社交选择 + 视觉卡片):

```bash
# 列出技能库里的 12 个领域与技能区
python -m autismcare train --list-skills

# 训练视频:按技能区自动带出发展序列目标与推荐方法(需要 Claude 密钥)
python -m autismcare train --skill-area regulation_strategies --name 乐乐 --age 6

# 用仓库自带的课程直接合成(免密钥);先加 --scenes-only 可以只出图审图
python -m autismcare train --script config/calm_breathing_module.json --slug calm_breathing

# 同一份课程 → 可点击的 HTML5 小游戏(不需要配音与 ffmpeg,完全离线)
python -m autismcare game --script config/calm_breathing_module.json --slug calm_breathing

# 逐语言出片:同一套无字底帧,中 / 英各一支视频
python packlang.py --script scripts/naming_feelings.v2.json --slug naming_feelings --langs zh,en
```

### 输入(config/example_story.yaml)

```yaml
child_name: 乐乐
age: 6
situation: 第一次去看牙医        # 必填:目标场景 / 情境
goal: 帮助孩子理解看牙医的流程,减少焦虑
interests: [恐龙, 小汽车]
sensory_notes: 对强光和尖锐声音敏感
reading_level: simple            # simple | medium
project_slug: dentist_visit      # 输出文件夹名(留空自动生成)
```

### 输出(output/&lt;slug&gt;/)

```
final.mp4          # 成品视频(1280x720,中英双语字幕 + 中文旁白;若未过校验则名为 final_DRAFT_needs_fix.mp4)
script.json        # 结构化脚本(含句型标注、引用、复核标记)
script.md          # 人类可读的双语脚本
citations.md       # 引用来源
guide.md           # 家长 / 老师使用指南 + 校验结果 + 售卖前复核清单
DISCLAIMER.txt     # 中英免责声明
scenes/            # 每屏幻灯 PNG(可用于二次剪辑)
```

## 架构

一句话:**知识库给规则,Claude 只做填充,门禁决定产物是成品还是草稿,媒体层的每个外部服务都可替换。**

```mermaid
flowchart TB
  subgraph IN["输入"]
    SPEC["孩子画像 + 目标情境 / 技能<br/>config/*.yaml 或命令行参数"]
    READY["已有脚本 / 课程 JSON<br/>--script(v1 / v2),或 --no-ai 内置样例"]
  end

  subgraph KB["循证知识库 knowledge/(YAML 数据)"]
    METHODS["methods/ 方法规则"]
    SKILLS["skills/ 12 个技能领域"]
    SAFETY["safety_rules 黑名单与阈值"]
    CITES["citations 文献库"]
  end

  CLAUDE(["Claude API<br/>JSON Schema 结构化输出"])
  GEN["generate.py<br/>规则 → 硬约束提示词"]
  MODEL["models.py<br/>StoryScript / TrainingModule<br/>pydantic 校验"]
  GATE{"validate.py<br/>安全门禁"}

  subgraph MEDIA["媒体层(每个外部服务一个可替换模块)"]
    ILLUS["illustrate.py + cast.py<br/>插画 + 固定角色锚点"]
    RENDER["render.py<br/>低刺激双语幻灯 / 卡片"]
    TTS["tts.py<br/>edge-tts / Azure 配音"]
    VIDEO["video.py<br/>ffmpeg 合成"]
    GAME["game.py<br/>HTML5 小游戏"]
  end

  subgraph OUT["产物 output/&lt;slug&gt;/"]
    MP4["final.mp4<br/>未过门禁 → final_DRAFT_needs_fix.mp4"]
    HTML["game.html"]
    CARDS["images/ 可打印视觉卡片"]
    DOCS["脚本 · 引用 · 使用指南 · 免责声明"]
  end

  SPEC --> GEN
  METHODS --> GEN
  SKILLS --> GEN
  GEN <--> CLAUDE
  GEN --> MODEL
  READY --> MODEL
  MODEL --> GATE
  SAFETY --> GATE
  GATE -->|"通过 / 草稿"| ILLUS
  GATE --> GAME
  ILLUS -->|"失败则回退图标页"| RENDER
  RENDER --> VIDEO
  TTS --> VIDEO
  VIDEO --> MP4
  GAME --> HTML
  RENDER --> CARDS
  GATE -->|"校验结果"| DOCS
  CITES --> DOCS
```

模块依赖图、训练管线时序图、失败处理流程见 **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**。

## 项目结构

```
autismcare/            # Python 包
  cli.py               # 命令行入口:generate / train / game;统一错误出口与退出码
  pipeline.py          # 端到端编排(社交故事视频 / 训练视频 / 小游戏)
  models.py            # 数据模型(pydantic):StorySpec、StoryScript、TrainingModule…
  content_v2.py        # 多语言内容模型 v2(zh / en / yue)+ 到 v1 的桥接
  knowledge.py         # 加载循证方法库 / 技能库 / 引用 / 安全规则
  generate.py          # 构造受约束提示词 + 调 Claude 结构化输出;含 --no-ai 样例
  validate.py          # 社交故事 lint + 训练模块门禁 + 黑名单用语
  cast.py              # 固定角色与场景锚点(跨页 / 跨视频画面一致)
  illustrate.py        # 插画(Pollinations / Flux);失败回退图标页;带缓存
  render.py            # Pillow 渲染低刺激双语幻灯与可打印卡片
  tts.py               # 配音:edge-tts(免费)/ Azure(更自然);带重试
  video.py             # ffmpeg 合成 / 拼接成片
  game.py              # 自成一体的 HTML5 小游戏(听故事 / 排顺序 / 配一配)
  multilang.py         # 逐语言成片(同一套无字底帧配不同语言)
  package.py           # 输出打包(脚本 / 引用 / 指南 / 免责)
  errors.py            # 统一异常层级(ConfigError / GenerationError / TTSError / MediaError)
packlang.py            # 逐语言出片的命令行入口
knowledge/             # 循证知识库(数据,可编辑 / 补充)
  methods/             # 方法总表 _registry.yaml + 7 个方法的规则文件
  skills/              # 12 个技能领域 → 技能区 → 发展序列目标
  citations.yaml  safety_rules.yaml  standards_cn.yaml  emotion_library.yaml
config/                # 输入示例 + 11 节自带课程(*_module.json)
scripts/               # 已生成的脚本 / 课程(含 v2 多语言样例)
design/  phase0/       # 视觉风格手册、游戏 / 视频选题、内容模型 v2 的设计与转换器
tests/                 # pytest 测试(不联网、不需要密钥)
docs/ARCHITECTURE.md   # 架构说明
.github/workflows/ci.yml
```

## 出错时会看到什么

外部服务(Claude、配音、图像服务、ffmpeg)失败时,命令行只打印"原因 + 建议",不打印 traceback:

```text
$ python -m autismcare generate --situation "理发"
· 调用 Claude 生成脚本(model=默认)…

错误:未找到 Anthropic API 密钥。
建议:复制 .env.example 为 .env 并填入 ANTHROPIC_API_KEY。也可以不走 API:--no-ai 用内置样例,或 --script <已生成的 json> 直接合成。
```

| 情况 | 处理 | 退出码 |
|---|---|---|
| 配置 / 脚本文件不存在、YAML 或 JSON 语法错、字段越界、技能区不存在或有歧义 | 指出文件、行列号或字段路径 | 2 |
| Claude:超时、断网、限流(429)、服务端故障(5xx / 529) | SDK 自动重试后仍失败才报错 | 1 |
| Claude:密钥缺失或无效、无权限、模型不存在、请求被拒 | 不重试,直接说明原因 | 1 |
| Claude:拒答、输出被截断、返回的 JSON 不合规 | 指出不合规的字段 | 1 |
| 配音:网络抖动、限流、服务端故障 | 退避重试 4 次 | 1 |
| 配音:Azure 密钥缺失 / 鉴权失败 / 语音或区域写错 | 立刻失败(重试无意义) | 1 |
| 插画:图像服务不可用 | 重试后**回退到图标页**,视频照常生成 | 0 |
| ffmpeg:找不到或合成失败 | 附 ffmpeg 报错的末尾部分 | 1 |

可调的环境变量:

| 变量 | 默认 | 作用 |
|---|---|---|
| `AUTISMCARE_API_RETRIES` | 3 | Claude SDK 的自动重试次数 |
| `AUTISMCARE_API_TIMEOUT` | SDK 默认 | Claude 请求超时(秒) |
| `AUTISMCARE_TTS_RETRIES` | 4 | 配音的总尝试次数 |
| `AUTISMCARE_IMAGE_RETRIES` | 8 | 每页插画的总尝试次数 |
| `AUTISMCARE_IMAGE` | pollinations | 设为 `none` 关闭插画,全部用图标页(离线可用) |
| `AUTISMCARE_DEBUG` | 未设置 | 设为 `1` 时打印完整 traceback |

## 测试与 CI

```bash
pip install -r requirements-dev.txt
pytest                       # 全部测试(400 个),约 25 秒
pytest -m "not integration"  # 跳过会真实调用 ffmpeg 的端到端测试,约 2 秒
pytest --cov                 # 覆盖率报告(当前行 + 分支覆盖 95%)
ruff check .                 # 静态检查
```

- **不联网、不需要任何密钥**:Claude、配音、图像服务都是打桩;`tests/conftest.py` 会拦截任何漏网的真实请求。
- **端到端测试用真实 ffmpeg**:配音换成静音片段,从脚本一路跑到 `final.mp4` 并核对成片时长。
- **自带课程是回归测试的一部分**:`config/`、`scripts/` 下每一节课都必须能加载并通过安全门禁,
  知识库里每条引用 / 方法 id 都必须能解析——改 YAML 或课程 JSON 时出的错会在 CI 里被拦下。
- CI(GitHub Actions)在每次 push / PR 时运行:ruff、Python 3.10–3.13(Ubuntu)+ Windows 上的全部测试、
  以及一次真实命令行的离线冒烟。

## 循证依据

第一版方法库聚焦 **Social Stories™(Carol Gray)**,规则(第一人称、正向、字面、句型基本比等)与引用见 `knowledge/`。
社交叙事 / 视觉支持被多项综述与标准(如 Wong et al. 2015;National Standards Project, 2015)列为循证实践。
**引用条目在商用前请核对原文卷期 / 页码 / DOI**(见 `knowledge/citations.yaml` 中 `verify: true` 的条目)。

## 路线图(后续)

- 泛化到「个性化干预活动方案」「情绪 / 社交技能」等更多内容类型(先复用文本层)。
- 「课程 = 多视频系列」的批量合辑与售卖包装。
- 可替换 TTS 接口接入更自然的商用中文语音;可选简笔插画素材库。
- Web / 桌面界面。
