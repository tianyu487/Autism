"""配音层:可切换后端的中英双语旁白合成。

后端由环境变量 AUTISMCARE_TTS 选择(CLI 的 --tts 会设置它):
- "edge"  : edge-tts,免费、无需密钥、需联网(默认)。
- "azure" : 微软 Azure 语音(REST + SSML),支持 gentle/affectionate 等情感风格,更自然;
            需 AZURE_SPEECH_KEY 与 AZURE_SPEECH_REGION。

对上层保持同一接口 synth(text, lang, out_path);换后端只改这里。
音色偏平和、语速偏慢,更适合自闭症儿童(清晰、可预期)。
"""

from __future__ import annotations

import asyncio
import os
import time
import urllib.error
from pathlib import Path
from xml.sax.saxutils import escape

from .errors import TTSError, env_int

# 默认中英文语音(可用环境变量覆盖)。
ZH_VOICE = "zh-CN-XiaoxiaoNeural"
EN_VOICE = "en-US-JennyNeural"
DEFAULT_RATE = "-12%"      # edge-tts 用;偏慢
DEFAULT_PITCH = "+0Hz"

# Azure 用:略慢一点即可(Azure 神经语音本身更自然,不宜过慢),以及情感风格。
AZURE_DEFAULT_RATE = "-6%"
AZURE_DEFAULT_STYLE = "gentle"   # gentle 温柔 / affectionate 亲切 / calm 平静 / cheerful 轻快

# 重试策略:外部服务抖动时退避重试;可用 AUTISMCARE_TTS_RETRIES 覆盖总尝试次数。
MAX_ATTEMPTS = 4
RETRY_BACKOFF = 0.6        # 第 n 次失败后等待 RETRY_BACKOFF * n 秒


def backend() -> str:
    return os.environ.get("AUTISMCARE_TTS", "edge").lower()


def zh_voice() -> str:
    return os.environ.get("AUTISMCARE_ZH_VOICE", ZH_VOICE)


def en_voice() -> str:
    return os.environ.get("AUTISMCARE_EN_VOICE", EN_VOICE)


# --------------------------------------------------------------------------
# edge-tts 后端(免费)
# --------------------------------------------------------------------------
async def _edge_async(text: str, voice: str, out_path: Path, rate: str, pitch: str) -> None:
    import edge_tts

    communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    await communicate.save(str(out_path))


def _synth_edge(text: str, lang: str, out_path: Path, rate: str, pitch: str) -> None:
    voice = zh_voice() if lang.startswith("zh") else en_voice()
    asyncio.run(_edge_async(text, voice, out_path, rate, pitch))


# --------------------------------------------------------------------------
# Azure 语音后端(REST + SSML,支持情感风格,更自然)
# --------------------------------------------------------------------------
def _synth_azure(text: str, lang: str, out_path: Path, rate: str) -> None:
    import urllib.request

    key = os.environ.get("AZURE_SPEECH_KEY")
    region = os.environ.get("AZURE_SPEECH_REGION")
    if not key or not region:
        raise TTSError(
            "使用 Azure 配音需要设置 AZURE_SPEECH_KEY 和 AZURE_SPEECH_REGION。",
            hint="在 .env 里填好这两项(见 .env.example),或改用免费的 --tts edge。",
            retryable=False,   # 缺配置:重试多少次都一样,立刻失败
        )
    voice = zh_voice() if lang.startswith("zh") else en_voice()
    style = os.environ.get("AUTISMCARE_AZURE_STYLE", AZURE_DEFAULT_STYLE) if lang.startswith("zh") else ""
    xml_lang = "zh-CN" if lang.startswith("zh") else "en-US"
    # Azure 用相对百分比语速;沿用传入的 rate(如 -6%)。
    inner = f'<prosody rate="{rate}">{escape(text)}</prosody>'
    if style:
        inner = f'<mstts:express-as style="{style}" styledegree="1">{inner}</mstts:express-as>'
    ssml = (
        '<speak version="1.0" '
        'xmlns="http://www.w3.org/2001/10/synthesis" '
        'xmlns:mstts="https://www.w3.org/2001/mstts" '
        f'xml:lang="{xml_lang}">'
        f'<voice name="{voice}">{inner}</voice></speak>'
    )
    url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
    req = urllib.request.Request(
        url, data=ssml.encode("utf-8"), method="POST",
        headers={
            "Ocp-Apim-Subscription-Key": key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
            "User-Agent": "autismcare",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            audio = resp.read()
    except urllib.error.HTTPError as e:
        raise _azure_http_error(e, region, voice) from e
    if not audio:
        raise TTSError("Azure 返回空音频。")
    Path(out_path).write_bytes(audio)


def _azure_http_error(e: urllib.error.HTTPError, region: str, voice: str) -> TTSError:
    """把 Azure 语音的 HTTP 状态码翻译成"原因 + 怎么办";4xx(除 408/429)重试无意义。"""
    code = e.code
    if code in (401, 403):
        return TTSError(
            f"Azure 语音鉴权失败({code}):密钥无效,或与区域 {region} 不匹配。",
            hint="核对 AZURE_SPEECH_KEY 与 AZURE_SPEECH_REGION(须与创建资源时的区域一致)。",
            retryable=False,
        )
    if code == 400:
        return TTSError(
            f"Azure 语音拒绝了请求(400):语音 {voice} 或情感风格可能不被支持。",
            hint="检查 --zh-voice / --zh-style(AUTISMCARE_AZURE_STYLE)是否为该语音支持的取值。",
            retryable=False,
        )
    if code == 404:
        return TTSError(
            f"Azure 语音端点不存在(404):区域 {region} 可能写错了。",
            hint="核对 AZURE_SPEECH_REGION(如 eastasia / southeastasia / eastus)。",
            retryable=False,
        )
    if code == 429:
        return TTSError("Azure 语音限流(429)。", hint="稍后重试,或降低生成频率。")
    return TTSError(f"Azure 语音服务返回 HTTP {code}。", hint="多为服务端暂时故障,稍后重试。")


# --------------------------------------------------------------------------
# 统一入口
# --------------------------------------------------------------------------
def synth(text: str, lang: str, out_path: Path,
          rate: str | None = None, pitch: str = DEFAULT_PITCH) -> Path:
    """合成一段语音到 out_path(mp3)。lang: 'zh' | 'en'。返回 out_path。

    这是可替换的核心接口:换 TTS 提供商时保持本函数签名不变即可。
    """
    text = (text or "").strip()
    if not text:
        raise ValueError("TTS 文本为空。")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    be = backend()
    attempts = env_int("AUTISMCARE_TTS_RETRIES", MAX_ATTEMPTS, minimum=1)
    last_err: Exception | None = None
    for attempt in range(attempts):
        try:
            if be == "azure":
                _synth_azure(text, lang, out_path, rate or AZURE_DEFAULT_RATE)
            else:
                _synth_edge(text, lang, out_path, rate or DEFAULT_RATE, pitch)
            if out_path.exists() and out_path.stat().st_size > 0:
                return out_path
            raise TTSError("TTS 输出为空文件。")
        except TTSError as e:
            if not e.retryable:      # 缺密钥 / 鉴权失败 / 参数非法:不重试,原样抛出
                raise
            last_err = e
        except ImportError as e:     # 依赖没装:重试无意义
            raise TTSError(
                f"配音后端 {be} 缺少依赖:{e}",
                hint="运行 pip install -r requirements.txt。",
                retryable=False,
            ) from e
        except Exception as e:  # noqa: BLE001 —— 外部服务抖动(网络 / 超时 / 5xx),统一重试
            last_err = e
        if attempt < attempts - 1:
            time.sleep(RETRY_BACKOFF * (attempt + 1))

    hint = getattr(last_err, "hint", "") or (
        "edge-tts 需要联网;检查网络 / 代理后重试。" if be != "azure" else "检查网络后重试。"
    )
    raise TTSError(
        f"TTS 合成失败(后端={be},已尝试 {attempts} 次):{last_err}", hint=hint,
    ) from last_err


def synth_scene_bilingual(narration_zh: str, narration_en: str, out_dir: Path, index: int
                          ) -> tuple[Path, Path]:
    """为一个场景生成中、英两段配音,返回 (zh_mp3, en_mp3)。"""
    out_dir = Path(out_dir)
    zh_path = synth(narration_zh, "zh", out_dir / f"scene_{index:02d}_zh.mp3")
    en_path = synth(narration_en, "en", out_dir / f"scene_{index:02d}_en.mp3")
    return zh_path, en_path
