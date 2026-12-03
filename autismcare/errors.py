"""统一的异常层级 + 环境变量安全读取。

设计目标:外部服务(Claude / Azure / edge-tts / ffmpeg)出错时,用户看到的是
"哪一步、为什么、怎么办"三句话,而不是一屏 traceback。

- AutismCareError : 所有"可预期失败"的基类,带 hint(下一步怎么做)与 exit_code。
- ConfigError     : 用户输入 / 配置文件 / 脚本 JSON 有问题(退出码 2)。
- GenerationError : 调用 Claude 生成脚本失败(鉴权、限流、网络、输出不合规…)。
- TTSError        : 配音合成失败;retryable 标记"重试有没有意义"。
- MediaError      : ffmpeg 合成失败或找不到 ffmpeg。

后三者同时继承 RuntimeError:它们替换的是原先直接抛出的 RuntimeError,
这样已有的 `except RuntimeError` 调用方行为不变。
"""

from __future__ import annotations

import os


class AutismCareError(Exception):
    """可预期的失败:CLI 会打印 message + hint 并以 exit_code 退出,不打印 traceback。"""

    exit_code = 1

    def __init__(self, message: str, *, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def __str__(self) -> str:
        return self.message


class ConfigError(AutismCareError):
    """输入有误:配置 YAML / 脚本 JSON 不存在、格式错误或字段不合规。"""

    exit_code = 2


class GenerationError(AutismCareError, RuntimeError):
    """调用 Claude 生成结构化内容失败。"""


class TTSError(AutismCareError, RuntimeError):
    """配音合成失败。retryable=False 表示重试无意义(如密钥缺失 / 鉴权失败)。"""

    def __init__(self, message: str, *, hint: str = "", retryable: bool = True) -> None:
        super().__init__(message, hint=hint)
        self.retryable = retryable


class MediaError(AutismCareError, RuntimeError):
    """ffmpeg 不可用或合成失败。"""


def env_int(name: str, default: int, *, minimum: int | None = None) -> int:
    """读取整数型环境变量;未设置、为空或不是整数时退回 default(不让坏配置在导入期崩溃)。"""
    raw = os.environ.get(name, "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        value = default
    if minimum is not None:
        value = max(minimum, value)
    return value


def env_float(name: str, default: float | None = None) -> float | None:
    """读取浮点型环境变量;未设置或不合法时退回 default。"""
    raw = os.environ.get(name, "").strip()
    try:
        return float(raw) if raw else default
    except ValueError:
        return default
