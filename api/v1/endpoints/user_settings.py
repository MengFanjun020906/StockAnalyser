# -*- coding: utf-8 -*-
"""用户自助接口：当前账号的模型与 API Key 配置。

安全约定：
1. API Key 只写不读，响应仅返回末 4 位掩码。
2. 仅允许操作当前登录账号自己的配置。
3. 所有变更写入安全审计。
"""

from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.deps import require_actor
from src.agent.llm_runtime import ALLOWED_LLM_PROVIDERS
from src.security.secrets_store import is_secret_store_available
from src.services import user_service

logger = logging.getLogger(__name__)

router = APIRouter()


class ModelSettingsUpdateRequest(BaseModel):
    """更新当前账号的模型配置。"""

    model_config = {"populate_by_name": True}

    provider: str = Field(..., max_length=32)
    model: str = Field(..., max_length=128)
    api_base: Optional[str] = Field(default=None, alias="apiBase", max_length=255)
    api_key: Optional[str] = Field(default=None, alias="apiKey", max_length=512)


def _settings_payload(settings: dict) -> dict:
    return {
        **settings,
        "allowedProviders": list(ALLOWED_LLM_PROVIDERS),
        "secretStoreAvailable": is_secret_store_available(),
    }


def _require_account(request: Request) -> dict:
    actor = require_actor(request)
    if not actor.get("id"):
        raise user_service.UserServiceError(
            "当前为本地单机模式，模型配置沿用服务端环境变量",
            code="local_mode",
        )
    return actor


@router.get("/model-settings", summary="Get my model settings")
async def get_my_model_settings(request: Request):
    """返回当前账号的模型配置（Key 仅掩码）。"""
    try:
        actor = _require_account(request)
    except user_service.UserServiceError as exc:
        return JSONResponse(status_code=400, content={"error": exc.code, "message": exc.message})
    return {"settings": _settings_payload(user_service.get_model_settings(actor.get("id")))}


@router.put("/model-settings", summary="Update my model settings")
async def update_my_model_settings(request: Request, body: ModelSettingsUpdateRequest):
    """保存模型与 Key；``apiKey`` 留空表示保留原 Key。"""
    try:
        actor = _require_account(request)
        settings = user_service.update_model_settings(
            int(actor["id"]),
            provider=body.provider,
            model=body.model,
            api_base=body.api_base,
            api_key=body.api_key,
        )
    except user_service.UserServiceError as exc:
        status_code = 400
        if exc.code == "unauthorized":
            status_code = 401
        return JSONResponse(status_code=status_code, content={"error": exc.code, "message": exc.message})

    user_service.record_audit(
        "user.model_settings.update",
        user_id=actor.get("id"),
        username=actor.get("username"),
        request=request,
        detail=f"provider={settings.get('provider')} model={settings.get('model')}",
    )
    return {"settings": _settings_payload(settings)}


@router.delete("/model-settings", summary="Clear my model settings")
async def delete_my_model_settings(request: Request):
    """清除当前账号的模型配置与 Key。"""
    try:
        actor = _require_account(request)
    except user_service.UserServiceError as exc:
        return JSONResponse(status_code=400, content={"error": exc.code, "message": exc.message})

    removed = user_service.clear_model_settings(int(actor["id"]))
    user_service.record_audit(
        "user.model_settings.clear",
        user_id=actor.get("id"),
        username=actor.get("username"),
        request=request,
        detail=f"removed={removed}",
    )
    return {"ok": True, "settings": _settings_payload(user_service.get_model_settings(actor.get("id")))}
