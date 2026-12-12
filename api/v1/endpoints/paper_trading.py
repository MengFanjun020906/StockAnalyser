# -*- coding: utf-8 -*-
"""Paper-trading shadow-book endpoints.

Every ``GET`` is a read-only projection of the isolated ``a.db`` / ``b.db``
ledgers.  The single ``POST /settle`` exists so the dashboard can bootstrap a
fresh server without SSH: it replays the same settlement the 18:00 background
task runs, and is still idempotent per session date.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from api.v1.schemas.common import ErrorResponse
from src.services.paper_trading_dashboard_service import (
    BOOKS,
    PaperTradingDashboardService,
    update_risk_config,
)

logger = logging.getLogger(__name__)

router = APIRouter()

_SETTLE_LOCK = threading.Lock()
_SETTLE_MIN_INTERVAL_SECONDS = 30.0
_last_settle_at: Optional[float] = None
_settle_state_lock = threading.Lock()


class RiskConfigUpdate(BaseModel):
    """Risk knobs persisted into the server `.env`; 0 disables each guard.

    Both fields are optional on purpose: omitting a field keeps the current
    value instead of silently resetting it to 0.
    """

    position_cap_pct: Optional[float] = Field(
        None, ge=0.0, le=100.0, description="单票仓位硬上限（%），留空表示不修改"
    )
    max_drawdown_pct: Optional[float] = Field(
        None, ge=0.0, le=100.0, description="组合最大回撤阈值（%），留空表示不修改"
    )


def _internal_error(message: str, exc: Exception) -> HTTPException:
    logger.error("%s: %s", message, exc, exc_info=True)
    return HTTPException(
        status_code=500,
        detail={"error": "internal_error", "message": f"{message}: {str(exc)}"},
    )


def _book_param(book: str) -> str:
    """Reject unknown book ids instead of silently falling back to ``A``."""

    value = str(book or "").strip().upper()
    if value not in BOOKS:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "invalid_book",
                "message": f"book 只能是 {' / '.join(BOOKS)}，收到 {book!r}",
            },
        )
    return value


def _settle_message(status: Optional[str], statuses: Dict[str, Optional[str]], as_of: Any) -> str:
    """Describe the real outcome per book instead of always claiming success."""

    from src.agent.paper_trading.runner import STATUS_NO_BAR, STATUS_OK, STATUS_REFUSED

    if status and status != STATUS_OK:
        return f"结算未执行：{status}"

    labels = {
        STATUS_OK: "已结算",
        STATUS_NO_BAR: f"缺少 {as_of} 的日线数据，未结算",
        STATUS_REFUSED: "结算日早于账本最新净值，已拒绝回写",
    }
    settled = [book for book, value in statuses.items() if value == STATUS_OK]
    skipped = {book: value for book, value in statuses.items() if value != STATUS_OK}

    if not statuses:
        return "结算未执行：没有可结算的账本"
    if not skipped:
        return f"已完成结算：{as_of}（{len(settled)} 本账本）"

    detail = "；".join(
        f"{book} 账本{labels.get(value or '', value or '状态未知')}"
        for book, value in skipped.items()
    )
    if settled:
        return f"部分结算完成：{as_of}，{''.join(settled)} 账本已结算；{detail}"
    return f"未完成结算：{as_of}，{detail}"


@router.get("/books", responses={500: {"model": ErrorResponse}}, summary="List paper-trading books")
def list_books() -> Dict[str, Any]:
    try:
        return PaperTradingDashboardService().books()
    except Exception as exc:
        raise _internal_error("List paper-trading books failed", exc)


@router.get("/overview", responses={500: {"model": ErrorResponse}}, summary="Get paper-trading account overview")
def get_overview(
    book: str = Query("A", description="Book id: A (AI action driven) or B (price-first)"),
) -> Dict[str, Any]:
    book = _book_param(book)
    try:
        return PaperTradingDashboardService().overview(book)
    except Exception as exc:
        raise _internal_error("Get paper-trading overview failed", exc)


@router.get("/positions", responses={500: {"model": ErrorResponse}}, summary="List paper-trading positions")
def get_positions(
    book: str = Query("A", description="Book id: A or B"),
) -> Dict[str, Any]:
    book = _book_param(book)
    try:
        return PaperTradingDashboardService().positions(book)
    except Exception as exc:
        raise _internal_error("Get paper-trading positions failed", exc)


@router.get("/nav", responses={500: {"model": ErrorResponse}}, summary="Get paper-trading NAV curve")
def get_nav(
    book: str = Query("A", description="Book id: A or B"),
    limit: int = Query(500, ge=1, le=2000, description="最多返回多少个净值点（按时间升序取尾部）"),
) -> Dict[str, Any]:
    book = _book_param(book)
    try:
        return PaperTradingDashboardService().nav(book, limit=limit)
    except Exception as exc:
        raise _internal_error("Get paper-trading NAV failed", exc)


@router.get("/trades", responses={500: {"model": ErrorResponse}}, summary="List recent paper-trading trades")
def get_trades(
    book: str = Query("A", description="Book id: A or B"),
    limit: int = Query(100, ge=1, le=500),
) -> Dict[str, Any]:
    book = _book_param(book)
    try:
        return PaperTradingDashboardService().trades(book, limit=limit)
    except Exception as exc:
        raise _internal_error("Get paper-trading trades failed", exc)


@router.get("/decisions", responses={500: {"model": ErrorResponse}}, summary="List paper-trading decisions")
def get_decisions(
    book: str = Query("A", description="Book id: A or B"),
    limit: int = Query(500, ge=1, le=2000, description="最多返回多少条决策（按入场日倒序）"),
) -> Dict[str, Any]:
    book = _book_param(book)
    try:
        return PaperTradingDashboardService().decisions(book, limit=limit)
    except Exception as exc:
        raise _internal_error("Get paper-trading decisions failed", exc)


@router.get(
    "/risk-config",
    responses={500: {"model": ErrorResponse}},
    summary="Get paper-trading risk settings",
)
def get_risk_config() -> Dict[str, Any]:
    try:
        return PaperTradingDashboardService().risk_config()
    except Exception as exc:
        raise _internal_error("Get paper-trading risk config failed", exc)


@router.put(
    "/risk-config",
    responses={400: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
    summary="Update paper-trading risk settings (writes the server .env)",
)
def put_risk_config(payload: RiskConfigUpdate) -> Dict[str, Any]:
    if payload.position_cap_pct is None and payload.max_drawdown_pct is None:
        raise HTTPException(
            status_code=400,
            detail={"error": "empty_update", "message": "至少需要提供 position_cap_pct 或 max_drawdown_pct"},
        )
    try:
        return update_risk_config(
            position_cap_pct=payload.position_cap_pct,
            max_drawdown_pct=payload.max_drawdown_pct,
        )
    except Exception as exc:
        raise _internal_error("Update paper-trading risk config failed", exc)


@router.post(
    "/settle",
    responses={409: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
    summary="Run one settlement session for both books (same as the 18:00 background task)",
)
def trigger_settlement(
    as_of: Optional[date] = Query(None, description="结算日；留空取最近一个已完成交易日"),
) -> Dict[str, Any]:
    """Bootstrap a fresh server without SSH; idempotent per session date."""

    global _last_settle_at

    from src.agent.paper_trading.runner import (
        STATUS_DISABLED,
        run_paper_books,
    )

    now = time.monotonic()
    if not _SETTLE_LOCK.acquire(blocking=False):
        raise HTTPException(
            status_code=409,
            detail={"error": "settle_busy", "message": "已有结算任务在执行，请稍后再试"},
        )
    try:
        with _settle_state_lock:
            if (
                _SETTLE_MIN_INTERVAL_SECONDS > 0
                and _last_settle_at is not None
                and now - _last_settle_at < _SETTLE_MIN_INTERVAL_SECONDS
            ):
                wait = round(_SETTLE_MIN_INTERVAL_SECONDS - (now - _last_settle_at), 1)
                raise HTTPException(
                    status_code=429,
                    detail={
                        "error": "settle_rate_limited",
                        "message": f"结算过于频繁，请 {wait} 秒后再试",
                    },
                )
            _last_settle_at = now
        result = run_paper_books(as_of=as_of, write_report=False)
    except HTTPException:
        raise
    except Exception as exc:
        raise _internal_error("Trigger paper-trading settlement failed", exc)
    finally:
        _SETTLE_LOCK.release()

    books = result.get("books") or {}
    statuses = {book: (payload or {}).get("status") for book, payload in books.items()}
    status = result.get("status")

    if status == STATUS_DISABLED:
        message = "模拟盘未启用：请先设置 AGENT_PAPER_TRADING_ENABLED=true 并重启服务"
    else:
        message = _settle_message(status, statuses, result.get("as_of"))

    return {
        "status": status,
        "as_of": result.get("as_of"),
        "books": statuses,
        "message": message,
    }
