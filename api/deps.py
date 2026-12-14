# -*- coding: utf-8 -*-
"""
===================================
API 依赖注入模块
===================================

职责：
1. 提供数据库 Session 依赖
2. 提供配置依赖
3. 提供服务层依赖
"""

from typing import Generator, Optional

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from src.storage import DatabaseManager
from src.config import get_config, Config
from src.services.system_config_service import SystemConfigService

# 认证关闭时（本地单机模式）视为本机管理员
_LOCAL_ADMIN_ACTOR = {
    "id": 0,
    "username": "local",
    "role": "admin",
    "is_active": True,
    "session_epoch": 0,
}


def get_db() -> Generator[Session, None, None]:
    """
    获取数据库 Session 依赖
    
    使用 FastAPI 依赖注入机制，确保请求结束后自动关闭 Session
    
    Yields:
        Session: SQLAlchemy Session 对象
        
    Example:
        @router.get("/items")
        async def get_items(db: Session = Depends(get_db)):
            ...
    """
    db_manager = DatabaseManager.get_instance()
    session = db_manager.get_session()
    try:
        yield session
    finally:
        session.close()


def get_config_dep() -> Config:
    """
    获取配置依赖
    
    Returns:
        Config: 配置单例对象
    """
    return get_config()


def get_database_manager() -> DatabaseManager:
    """
    获取数据库管理器依赖
    
    Returns:
        DatabaseManager: 数据库管理器单例对象
    """
    return DatabaseManager.get_instance()


def get_system_config_service(request: Request) -> SystemConfigService:
    """Get app-lifecycle shared SystemConfigService instance."""
    service = getattr(request.app.state, "system_config_service", None)
    if service is None:
        service = SystemConfigService()
        request.app.state.system_config_service = service
    return service


def get_request_user(request: Request) -> Optional[dict]:
    """返回认证中间件注入的当前用户（未登录为 None）。"""
    state = getattr(request, "state", None)
    return getattr(state, "user", None) if state is not None else None


def require_actor(request: Request) -> dict:
    """返回当前操作者；认证关闭时视为本机管理员。"""
    user = get_request_user(request)
    if user is not None:
        return user
    from src.auth import is_auth_enabled
    if not is_auth_enabled():
        return dict(_LOCAL_ADMIN_ACTOR)
    raise HTTPException(status_code=401, detail={"error": "unauthorized", "message": "Login required"})


def require_admin_user(request: Request) -> dict:
    """要求管理员角色；非管理员统一返回 404，避免暴露管理接口。"""
    actor = require_actor(request)
    if actor.get("role") != "admin":
        raise HTTPException(status_code=404, detail={"error": "not_found", "message": "Not found"})
    return actor
