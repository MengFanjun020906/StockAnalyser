# -*- coding: utf-8 -*-
"""用户级分析并发与每日配额。

设计取舍：
1. 并发控制是进程内计数（服务端为单 uvicorn 进程），超限直接 429，不做排队。
2. 每日配额复用 ``security_audit_log`` 的 ``analysis.trace.run`` 记录计数，
   不额外建表，也自然带上审计痕迹。
3. 仅在开启登录（``ADMIN_AUTH_ENABLED=true``）时生效，避免影响本地单机调试。
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Dict, Optional

from src.auth import is_auth_enabled
from src.services import user_service

logger = logging.getLogger(__name__)

ANALYSIS_AUDIT_ACTION = "analysis.trace.run"

_slots: Dict[int, int] = {}
_slots_lock = threading.Lock()


class AnalysisQuotaExceeded(Exception):
    """并发或每日配额超限。"""

    def __init__(self, message: str, code: str = "analysis_quota_exceeded"):
        super().__init__(message)
        self.message = message
        self.code = code


def _limits(config: Any) -> tuple[int, int]:
    concurrency = max(1, int(getattr(config, "user_analysis_concurrency", 2) or 2))
    daily_limit = max(0, int(getattr(config, "user_daily_analysis_limit", 50) or 0))
    return concurrency, daily_limit


def active_count(user_id: int) -> int:
    with _slots_lock:
        return int(_slots.get(int(user_id), 0))


def acquire(actor: Optional[Dict[str, Any]], config: Any) -> Optional[int]:
    """占用一个分析槽位；返回用于释放的 user_id，None 表示不受配额约束。"""
    user_id = int((actor or {}).get("id") or 0)
    if user_id <= 0 or not is_auth_enabled():
        return None

    concurrency, daily_limit = _limits(config)
    used_today = user_service.count_audit_actions_today(user_id, ANALYSIS_AUDIT_ACTION)
    if daily_limit > 0 and used_today >= daily_limit:
        raise AnalysisQuotaExceeded(f"今日分析次数已达上限（{daily_limit} 次），请明天再试")

    with _slots_lock:
        running = int(_slots.get(user_id, 0))
        if running >= concurrency:
            raise AnalysisQuotaExceeded(
                f"当前已有 {running} 个分析任务在运行，请等待完成后再试",
                code="analysis_concurrency_limited",
            )
        _slots[user_id] = running + 1
    return user_id


def release(user_id: Optional[int]) -> None:
    """释放之前占用的槽位（幂等）。"""
    if not user_id:
        return
    with _slots_lock:
        running = int(_slots.get(int(user_id), 0))
        if running <= 1:
            _slots.pop(int(user_id), None)
        else:
            _slots[int(user_id)] = running - 1


def reset_state() -> None:
    """测试用：清空进程内计数。"""
    with _slots_lock:
        _slots.clear()
