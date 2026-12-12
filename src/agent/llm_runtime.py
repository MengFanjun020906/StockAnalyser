# -*- coding: utf-8 -*-
"""用户级 LLM 运行时配置。

Web 多用户模式下，每次 Agent 分析通过 contextvar 携带“本次请求使用哪个模型、
哪个 API Key”。``LLMToolAdapter`` 构造时读取该上下文，从而在同一进程内为不同
用户使用各自的 Key，而不改动全局 ``Config``。

上下文为空时（CLI、定时任务、机器人、单元测试）行为与改造前一致，继续走全局
配置；因此该模块对既有单用户部署是纯增量。
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Any, Dict, Iterator, Optional

# 用户可自助配置的模型提供方；其它 OpenAI 兼容网关通过 openai + api_base 接入。
ALLOWED_LLM_PROVIDERS = ("deepseek", "openai", "anthropic", "gemini", "openrouter")

USER_LLM_KEY_REQUIRED_MESSAGE = (
    "你还没有配置自己的模型 API Key。请在「我的模型配置」中填写后重试。"
)


class UserLLMKeyRequired(Exception):
    """非管理员用户尚未配置自己的 API Key。"""


@dataclass(frozen=True)
class UserLLMRuntime:
    """一次分析请求使用的 LLM 身份（模型 + Key）。"""

    user_id: int
    username: str
    provider: str = ""
    model: str = ""       # litellm 全名，例如 deepseek/deepseek-chat
    api_key: str = ""
    api_base: str = ""

    @property
    def uses_user_key(self) -> bool:
        return bool(self.api_key and self.model)


_runtime: ContextVar[Optional[UserLLMRuntime]] = ContextVar("agent_user_llm_runtime", default=None)


def get_llm_runtime() -> Optional[UserLLMRuntime]:
    """返回当前上下文中的用户级 LLM 配置；未设置时为 None。"""
    return _runtime.get()


@contextmanager
def llm_runtime_scope(runtime: Optional[UserLLMRuntime]) -> Iterator[None]:
    """在作用域内绑定用户级 LLM 配置（嵌套调用安全）。"""
    token: Token = _runtime.set(runtime)
    try:
        yield
    finally:
        _runtime.reset(token)


def normalize_provider(provider: str) -> str:
    """校验并归一化模型提供方。"""
    value = (provider or "").strip().lower()
    if value not in ALLOWED_LLM_PROVIDERS:
        raise ValueError(f"不支持的模型提供方：{provider}")
    return value


def build_litellm_model(provider: str, model: str) -> str:
    """把用户填写的 provider + model 组合成 litellm 模型名。"""
    provider_key = normalize_provider(provider)
    model_key = (model or "").strip()
    if not model_key:
        raise ValueError("请填写模型名称")
    if "/" in model_key:
        prefix, _, rest = model_key.partition("/")
        if prefix.strip().lower() != provider_key or not rest.strip():
            raise ValueError("模型名称与所选提供方不一致")
        return f"{provider_key}/{rest.strip()}"
    return f"{provider_key}/{model_key}"


def resolve_user_llm_runtime(
    actor: Optional[Dict[str, Any]],
    config: Any = None,
) -> Optional[UserLLMRuntime]:
    """按请求身份解析本次分析应使用的 LLM 配置。

    - 用户已配置自己的 Key：始终优先使用用户 Key。
    - 未配置：管理员可按 ``ADMIN_ALLOW_GLOBAL_KEY_FALLBACK`` 回退到全局 Key，
      返回 None 表示沿用全局配置。
    - 未配置的普通用户：抛 ``UserLLMKeyRequired``，避免消耗他人额度。
    """
    actor = actor or {}
    user_id = int(actor.get("id") or 0)
    role = str(actor.get("role") or "")
    username = str(actor.get("username") or "")

    if user_id > 0:
        from src.services import user_service

        settings = user_service.get_model_settings_secret(user_id)
        if settings and settings.get("api_key"):
            try:
                model = build_litellm_model(settings.get("provider", ""), settings.get("model", ""))
            except ValueError:
                model = ""
            if model:
                return UserLLMRuntime(
                    user_id=user_id,
                    username=username,
                    provider=settings.get("provider", ""),
                    model=model,
                    api_key=settings["api_key"],
                    api_base=settings.get("api_base", "") or "",
                )

    allow_fallback = True
    if config is not None:
        allow_fallback = bool(getattr(config, "admin_allow_global_key_fallback", True))
    if role == "admin" and allow_fallback:
        return None

    raise UserLLMKeyRequired(USER_LLM_KEY_REQUIRED_MESSAGE)


__all__ = [
    "ALLOWED_LLM_PROVIDERS",
    "USER_LLM_KEY_REQUIRED_MESSAGE",
    "UserLLMKeyRequired",
    "UserLLMRuntime",
    "build_litellm_model",
    "get_llm_runtime",
    "llm_runtime_scope",
    "normalize_provider",
    "resolve_user_llm_runtime",
]
