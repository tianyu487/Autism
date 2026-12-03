# 架构说明 · autismcare

本文说明 autismcare 的分层、三条内容管线的数据流,以及外部服务失败时的处理方式。
README 里有一张总览图;这里是细节。

## 1. 设计原则

| 原则 | 落在代码里的样子 |
|---|---|
| **循证骨架 + AI 填充** | 规则、引用、技能目标都是 `knowledge/` 里的 YAML 数据;`generate.py` 只负责把它们拼成硬约束提示词,Claude 只做个性化填充 |
| **AI 的产出不被直接信任** | Claude 用 JSON Schema 结构化输出 → pydantic 校验结构 → `validate.py` 安全门禁(句型配比、第一人称、黑名单用语、练习回合数)→ 未通过的产物文件名带 `DRAFT` |
| **每个外部服务都可替换、可缺席** | 配音、插画、合成各占一个模块、一个函数签名;没有密钥用 `--no-ai` / `--script`,没有图像服务回退到图标页 |
| **所有产物默认是草稿** | `ValidationReport.review_required` 恒为 `True`;每个产物包都带中英免责声明与售卖前复核清单 |

## 2. 分层与模块依赖

箭头表示"调用 / 依赖"。只有最右一列的模块会接触网络或外部进程。

```mermaid
flowchart LR
  subgraph L1["入口"]
    CLI["cli.py<br/>generate / train / game"]
    PACK["packlang.py<br/>逐语言出片"]
  end

  subgraph L2["编排"]
    PIPE["pipeline.py<br/>三条端到端管线"]
    ML["multilang.py<br/>v2 内容 → 每语言一支视频"]
  end

  subgraph L3["内容与规则(纯逻辑,不联网)"]
    MODELS["models.py<br/>pydantic 数据模型"]
    V2["content_v2.py<br/>多语言内容模型 + v1 桥接"]
    KNOW["knowledge.py<br/>读取循证知识库"]
    VAL["validate.py<br/>安全门禁"]
    CAST["cast.py<br/>固定角色与场景锚点"]
    RENDER["render.py<br/>Pillow 渲染幻灯 / 卡片"]
    GAME["game.py<br/>HTML5 小游戏"]
    PKG["package.py<br/>脚本 / 引用 / 指南 / 免责"]
  end

  subgraph L4["外部服务适配(可替换)"]
    GEN["generate.py<br/>Claude 结构化输出"]
    TTS["tts.py<br/>edge-tts / Azure"]
    ILLUS["illustrate.py<br/>Pollinations (Flux)"]
    VIDEO["video.py<br/>ffmpeg"]
  end

  ERR["errors.py<br/>统一异常层级"]

  CLI --> PIPE
  PACK --> ML
  PIPE --> GEN & VAL & RENDER & GAME & PKG & CAST
  PIPE --> TTS & ILLUS & VIDEO
  PIPE --> V2
  ML --> V2 & RENDER & TTS & VIDEO
  GEN --> KNOW & MODELS
  VAL --> KNOW & MODELS
  PKG --> KNOW
  V2 --> MODELS
  GEN -.-> ERR
  TTS -.-> ERR
  VIDEO -.-> ERR
  CLI -.-> ERR
```

`knowledge/` 目录是数据而不是代码:

| 文件 | 内容 | 谁读它 |
|---|---|---|
| `methods/_registry.yaml` | 20 种循证方法总表(哪些已可生成、对应内容类型) | `knowledge.pick_method_for_area` |
| `methods/<id>.yaml` | 单个方法的写作规则、句型定义、阈值、引用 | `generate`(拼提示词)、`validate`(阈值) |
| `skills/<domain>.yaml` | 12 个技能领域 → 技能区 → 发展序列目标 → 推荐方法 | `generate.resolve_skill_context` |
| `citations.yaml` | 文献库(`verify: true` 表示商用前需核对原文) | `package`(生成 citations.md) |
| `safety_rules.yaml` | 黑名单用语、lint 阈值、免责声明 | `validate`、`package` |

## 3. 三条管线

三条管线共用"取得内容 → 门禁 → 渲染 → 打包",区别只在中间的媒体步骤。

| 命令 | 内容模型 | 媒体步骤 | 主要产物 |
|---|---|---|---|
| `generate` | `StoryScript`(社交故事) | 幻灯 → 配音 → ffmpeg | `final.mp4` + 脚本 / 引用 / 指南 |
| `train` | `TrainingModule`(训练模块) | 插画(带角色锚点)→ 幻灯 → 配音 → ffmpeg | `final.mp4` + 可打印卡片 + 训练指南 |
| `game` | `TrainingModule` | 无(不需要配音与 ffmpeg) | `game.html` + 卡片 + 指南 |

训练模块管线(步骤最多的一条):

```mermaid
sequenceDiagram
  autonumber
  participant U as 用户 / CLI
  participant P as pipeline
  participant G as generate (Claude)
  participant V as validate
  participant I as illustrate (Flux)
  participant R as render
  participant T as tts
  participant F as video (ffmpeg)
  participant K as package

  U->>P: train --skill-area ... 或 --script module.json
  alt 需要 AI 生成
    P->>G: TrainingSpec + 技能库上下文
    G-->>P: TrainingModule(JSON Schema + pydantic 校验)
  else --script / --no-ai
    P->>P: 直接载入(v1 直通,v2 自动降级)
  end
  P->>V: validate_training(module)
  V-->>P: ValidationReport(passed / errors / warnings)
  loop 每一页(标题、开场、示范、练习、选择、收尾)
    P->>I: 画面描述 + 角色 / 场景锚点 + seed
    alt 拿到插画
      I-->>R: 插画 → 铺满画布 + 字幕带
    else 多次重试仍失败
      I-->>R: None → 回退到极简图标页
    end
  end
  opt 不是 --scenes-only
    loop 每一页
      P->>T: 中文旁白(可选英文)
      P->>F: 画面 + 配音 + 留白 → 片段
    end
    P->>F: 无损拼接
    F-->>P: final.mp4(未过门禁则为 final_DRAFT_needs_fix.mp4)
  end
  P->>K: module.json / script.md / citations.md / guide.md / DISCLAIMER.txt
  P-->>U: 输出目录 + 是否通过门禁
```

几个值得知道的设计点:

- **练习回合的"留白"是训练效果的核心**:`PracticeTrial.pause_seconds` 会原样变成该页结尾的静音时长,
  让孩子有时间自己作答;门禁要求至少 2 个练习回合。
- **角色一致性靠三件事**:统一的风格串(`illustrate.STYLE`)、固定 seed、`cast.py` 的角色 / 场景锚点。
  锚点在提示词清洗**之后**追加,不会被"去对白"的清洗器剪掉。
- **插画有缓存**(`output/<slug>/_illus/`):重跑只请求缺失的页;`--reuse-scenes` 进一步保留人工手改过的成品页。
- **内容模型 v2**(`content_v2.py`)把每段文本变成 `{zh, en, yue}` 容器并区分字幕与旁白;
  现有管线仍吃扁平的 v1,`load_training_any` 负责自动识别与降级。

## 4. 失败处理

外部依赖有四个,各自的失败方式不同,处理策略也不同:

```mermaid
flowchart TD
  START(["一次外部调用"]) --> WHICH{"哪个服务?"}

  WHICH -->|"Claude API"| C1{"失败类型"}
  C1 -->|"超时 / 断网 / 429 / 5xx"| C2["SDK 自动重试<br/>AUTISMCARE_API_RETRIES,默认 3"]
  C2 -->|"仍失败"| CE["GenerationError<br/>原因 + 建议"]
  C1 -->|"401 / 403 / 404 / 400<br/>没有密钥"| CE
  C1 -->|"拒答 / 被截断 / 非法 JSON<br/>字段不合规"| CE

  WHICH -->|"配音 edge-tts / Azure"| T1{"重试有意义吗?"}
  T1 -->|"网络抖动 / 429 / 5xx / 空音频"| T2["退避重试<br/>0.6s、1.2s、1.8s,共 4 次"]
  T2 -->|"仍失败"| TE["TTSError"]
  T1 -->|"缺密钥 / 401 / 403 / 400 / 404<br/>依赖没装"| TE

  WHICH -->|"插画 Pollinations"| P1["重试 8 次,退避最长 20s"]
  P1 -->|"仍失败"| P2["不报错:回退到图标页<br/>视频照常生成"]

  WHICH -->|"ffmpeg"| F1["找不到二进制 / 退出码非 0"]
  F1 --> FE["MediaError<br/>附 stderr 末尾 1500 字"]

  CE --> EXIT["CLI:打印 错误 + 建议<br/>退出码 1,不打印 traceback"]
  TE --> EXIT
  FE --> EXIT
```

- 输入问题(配置文件不存在、YAML / JSON 语法错、字段越界、技能区不存在或有歧义)统一是 `ConfigError`,退出码 **2**,
  报错会指出文件路径、行列号或字段路径。
- `GenerationError` / `TTSError` / `MediaError` 同时继承 `RuntimeError`,把 autismcare 当库用的代码里原有的
  `except RuntimeError` 仍然有效。
- 需要完整 traceback 时设置 `AUTISMCARE_DEBUG=1`。
- 未预期的程序错误(真正的 bug)不会被吞掉,照常抛出。

## 5. 测试策略

| 层 | 怎么测 | 文件 |
|---|---|---|
| 知识库与自带课程 | 数据回归:每个 YAML 的引用 / 方法 id 都能解析;每节自带课程都能加载并通过门禁 | `test_knowledge.py`、`test_content_library.py` |
| 纯逻辑 | 直接单测 | `test_models.py`、`test_validate.py`、`test_cast.py`、`test_content_v2.py`、`test_multilang.py` |
| 渲染与打包 | 真实渲染到临时目录,断言尺寸、关键像素、文件内容 | `test_render.py`、`test_game_and_package.py` |
| 外部服务适配 | 打桩:假的 `anthropic` 模块、假的 `urlopen`、记录型 `sleep`;逐一覆盖每类失败 | `test_generate.py`、`test_tts.py`、`test_illustrate.py`、`test_video.py` |
| 命令行 | 调用 `cli.main([...])`,断言退出码与 stderr | `test_cli.py` |
| 端到端 | **真实 ffmpeg**,配音换成静音片段,插画关闭 → 断言成片时长、产物包 | `test_pipeline.py`(`integration` 标记) |

全部测试不联网、不需要密钥;`tests/conftest.py` 会拦截任何未打桩的网络请求。
