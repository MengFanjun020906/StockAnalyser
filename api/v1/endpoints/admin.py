# -*- coding: utf-8 -*-
"""管理员接口：用户管理与邀请码签发。"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.deps import require_admin_user
from src.services import user_service

logger = logging.getLogger(__name__)

router = APIRouter()


class UserActiveRequest(BaseModel):
    """启用/禁用用户。"""

    active: bool


class InviteCreateRequest(BaseModel):
    """签发邀请码。"""

    model_config = {"populate_by_name": True}

    note: Optional[str] = Field(default=None, max_length=128)
    ttl_hours: int = Field(default=user_service.INVITE_TTL_HOURS_DEFAULT, alias="ttlHours", ge=1, le=168)
    max_uses: int = Field(default=1, alias="maxUses", ge=1, le=20)


@router.get("/users", summary="List users")
async def list_users(request: Request):
    """管理员查看用户列表。"""
    require_admin_user(request)
    return {"items": user_service.list_users()}


@router.post("/users/{user_id}/active", summary="Enable or disable a user")
async def update_user_active(request: Request, user_id: int, body: UserActiveRequest):
    """启用或禁用账号；禁用后其会话立即失效。"""
    actor = require_admin_user(request)
    try:
        user = user_service.set_user_active(user_id, body.active, actor_id=actor.get("id"))
    except user_service.UserServiceError as exc:
        status_code = 404 if exc.code == "not_found" else 400
        return JSONResponse(status_code=status_code, content={"error": exc.code, "message": exc.message})
    if not body.active:
        user_service.invalidate_user_sessions(user_id)
    user_service.record_audit(
        "admin.user.enable" if body.active else "admin.user.disable",
        user_id=actor.get("id"),
        username=actor.get("username"),
        request=request,
        detail=f"target_user_id={user_id}",
    )
    return {"ok": True, "user": user}


@router.get("/invites", summary="List invites")
async def list_invites(request: Request):
    """管理员查看邀请码（只返回提示位，不返回明文）。"""
    require_admin_user(request)
    return {"items": user_service.list_invites()}


@router.post("/invites", summary="Create invite code")
async def create_invite(request: Request, body: InviteCreateRequest):
    """签发一次性邀请码，明文仅在本响应返回。"""
    actor = require_admin_user(request)
    invite, code = user_service.create_invite(
        created_by=actor.get("id"),
        note=body.note,
        ttl_hours=body.ttl_hours,
        max_uses=body.max_uses,
    )
    return {"invite": invite, "code": code}


@router.delete("/invites/{invite_id}", summary="Revoke invite code")
async def revoke_invite(request: Request, invite_id: int):
    """吊销邀请码。"""
    actor = require_admin_user(request)
    if not user_service.revoke_invite(invite_id, actor_id=actor.get("id")):
        return JSONResponse(status_code=404, content={"error": "not_found", "message": "邀请码不存在"})
    return {"ok": True}
